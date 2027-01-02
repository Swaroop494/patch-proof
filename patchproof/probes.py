"""Runs inside the sandbox, in a child process next to the shop: makes traffic and reports what happened.

Usage: probes.py request.json answer.json, with the source tree as the working directory.
"""

import asyncio
import gc
import importlib
import itertools
import json
import random
import re
import sys
import time
import tracemalloc
from pathlib import Path

import httpx
from app.testing import running_shop
from invariants import violations

BENCH = Path(__file__).resolve().parent
MAX_RECORDS = 4000
SCENARIO_S = 15  # a healthy one needs a few seconds
_VOLATILE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"  # uuid
    r"|\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?"  # time
    r"|\b[a-z]+_[0-9A-Za-z]{12,}\b|\b[0-9a-f]{16,}\b"  # prefixed and plain random ids
)


def _app_memory() -> tuple[float, list[dict]]:
    """KB held by allocations made in the shop's own lines, without the harness and its captured telemetry."""
    gc.collect()
    keep = [tracemalloc.Filter(True, "*/app/*"), tracemalloc.Filter(False, "*/app/testing.py"),
            tracemalloc.Filter(False, "*/app/common/telemetry.py"), tracemalloc.Filter(False, "*/app/provider/*")]  # fmt: skip
    stats = tracemalloc.take_snapshot().filter_traces(keep).statistics("lineno")
    lines = [{"file": "app/" + s.traceback[0].filename.rsplit("/app/", 1)[1], "line": s.traceback[0].lineno, "kb": s.size / 1024}
             for s in stats]  # fmt: skip
    return sum(line["kb"] for line in lines), lines


class _Balanced(httpx.AsyncBaseTransport):
    """Takes turns between the instances of a service, as a load balancer does."""

    def __init__(self, instances: list) -> None:
        self.app, self._turns = instances[0].app, itertools.cycle(instances)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await next(self._turns).handle_async_request(request)


async def _balance(shop) -> None:
    """Two instances of every service that changes data: what one keeps in its memory, the other does not see."""
    for name in ("orders", "inventory", "payments"):
        first, known = shop.network.apps[name], set(shop.network.apps)
        await shop.replica(name)
        (alias,) = set(shop.network.apps) - known
        shop.network.apps[name] = _Balanced([first, shop.network.apps[alias]])


async def _sampled(shop, work) -> list[dict]:
    """Run `work` and sample the traffic ten times a second, for the charts."""
    marks, started = [(0.0, len(shop.spans))], time.monotonic()

    async def sample() -> None:
        while True:
            await asyncio.sleep(0.1)
            marks.append((time.monotonic() - started, len(shop.spans)))

    sampler = asyncio.create_task(sample())
    try:
        await work
    finally:
        sampler.cancel()
    marks.append((time.monotonic() - started, len(shop.spans)))
    return charts([(t, shop.spans[a:b]) for (_, a), (t, b) in zip(marks, marks[1:], strict=False)])


def charts(windows: list[tuple[float, list[dict]]]) -> list[dict]:
    """Latency, errors and queries over time, from the spans that ended in each window."""
    latency, errors, queries = [], [], []
    for t, spans in windows:
        window = [s for s in spans if s.get("route") and "db_queries" in s["attrs"]]
        if window:
            slow = sorted(s["duration_ms"] for s in window)[int(len(window) * 0.95)]
            latency.append([round(t, 2), round(slow, 1)])
            errors.append([round(t, 2), sum((s["status"] or 0) >= 500 for s in window)])
            queries.append([round(t, 2), sum(s["attrs"]["db_queries"] for s in window)])
    return [
        {"name": "p95 latency", "unit": "ms", "points": latency, "limit": 250},
        {"name": "Server errors", "unit": "responses", "points": errors, "limit": None},
        {"name": "Database queries", "unit": "queries", "points": queries, "limit": None},
    ]


async def observe(request: dict) -> dict:
    """Traffic once for the telemetry and the business rules, then twice more to see what memory it leaves behind."""
    scenario = importlib.import_module(f"scenarios.{request['scenario']}")
    async with running_shop() as shop:
        await _balance(shop)
        series = await _sampled(shop, scenario.run(shop))
        broken = await violations(shop.db)
        logs, spans = shop.logs[:MAX_RECORDS], shop.spans[:MAX_RECORDS]
        tracemalloc.start()
        held = []
        for _ in range(2):
            await shop.reset()
            shop.logs.clear()
            shop.spans.clear()
            await scenario.run(shop)
            held.append(_app_memory())
        tracemalloc.stop()
    (before, lines), (after, grown) = held
    earlier = {(line["file"], line["line"]): line["kb"] for line in lines}
    top = [{**line, "kb": line["kb"] - earlier.get((line["file"], line["line"]), 0)} for line in grown]
    top = sorted((line for line in top if line["kb"] > 8), key=lambda line: -line["kb"])[:5]
    return {"scenario": request["scenario"], "logs": logs, "spans": spans, "violations": broken, "series": series,
            "memory": {"growth_kb": max(0.0, after - before), "top": top}}  # fmt: skip


def _fill(value, saved: dict):
    if isinstance(value, str):
        if (whole := re.fullmatch(r"\{(\w+)\}", value)) and whole[1] in saved:
            return saved[whole[1]]
        return re.sub(r"\{(\w+)\}", lambda m: str(saved.get(m[1], m[0])), value)
    if isinstance(value, dict):
        return {key: _fill(item, saved) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, saved) for item in value]
    return value


def _dig(body, path: str):
    for part in path.split("."):
        body = body[int(part)] if isinstance(body, list) else body[part]
    return body


async def replay(request: dict) -> dict:
    """Send a recording and return the answers, with ids and times replaced by their order of appearance."""
    steps = json.loads((BENCH / "recordings" / f"{request['recording']}.json").read_text())
    names: dict[str, str] = {}

    def steady(text: str) -> str:
        return _VOLATILE.sub(lambda m: names.setdefault(m[0], f"<{len(names) + 1}>"), text)

    saved, responses = {}, []
    async with running_shop() as shop:
        for step in steps:
            step = _fill(step, saved)
            headers = step.get("headers") or {}
            if "as_user" in step or step.get("admin"):
                headers = {**shop.auth(step.get("as_user", "admin"), admin=step.get("admin", False)), **headers}
            seen = len(shop.spans)
            response = await getattr(shop, step["service"]).request(step["method"], step["path"], json=step.get("json"), headers=headers)
            try:
                body = response.json()
            except ValueError:
                body = response.text
            for name, path in (step.get("save") or {}).items():
                try:
                    saved[name] = _dig(body, path)
                except (KeyError, IndexError, TypeError):
                    saved[name] = "missing"
            route = next((s["route"] for s in reversed(shop.spans[seen:])
                          if s.get("route") and s["service"] == step["service"] and "db_queries" in s["attrs"]), "")  # fmt: skip
            responses.append({"name": step["name"], "route": route, "status": response.status_code,
                              "body": json.loads(steady(json.dumps(body, sort_keys=True)))})  # fmt: skip
    return {"responses": responses}


async def load(request: dict) -> dict:
    """Every scenario once on a warm shop: route, latency and queries of each answered request, and how many crashed.

    A scenario that breaks off is named, and the next one gets a new shop: what broke must not slow it down.
    """
    samples, failed, broken, waiting = {}, {}, {}, list(request["scenarios"])
    while waiting:
        async with running_shop() as shop:
            while waiting:
                name = waiting.pop(0)
                await shop.reset()
                try:
                    async with asyncio.timeout(SCENARIO_S):
                        await importlib.import_module(f"scenarios.{name}").run(shop)
                except Exception as error:
                    broken[name] = f"{type(error).__name__}: {error}"
                    break
                requests = [s for s in shop.spans if s.get("route") and "db_queries" in s["attrs"]]
                samples[name] = [[s["route"], s["duration_ms"], s["attrs"]["db_queries"]] for s in requests if s["status"] < 500]
                failed[name] = len(requests) - len(samples[name])
    return {"samples": samples, "failed": failed, "broken": broken}


# Random operations

USERS, PRODUCTS = (1, 2, 3), (1, 2, 8, 13, 22)  # the last three are scarce
COUPONS = (None, None, "WELCOME10", "LAUNCH20", "FIVEOFF", "STUDIO50")


def _write(rng: random.Random, shop, orders: list[tuple[int, int]]):
    """One random change, as `(what it does, how to do it)`."""
    user, product, quantity = rng.choice(USERS), rng.choice(PRODUCTS), rng.choice((1, 1, 2, 3, 20))
    mine, admin = shop.auth(user), shop.auth(999, admin=True)
    kind = rng.choice(("add", "add", "checkout", "checkout", "pay", "pay", "pay", "cancel", "refund", "ship", "reprice", "webhooks"))
    if kind in ("pay", "cancel", "refund", "ship") and not orders:
        kind = "add"
    if kind == "add":
        body = {"product_id": product, "quantity": quantity}
        return f"user {user} adds {quantity} of product {product}", lambda: shop.orders.post("/cart/items", json=body, headers=mine)
    if kind == "checkout":
        key, coupon = f"key-{rng.randrange(6)}", rng.choice(COUPONS)

        async def checkout() -> None:
            answer = await shop.orders.post("/checkout", json={"coupon": coupon}, headers={**mine, "Idempotency-Key": key})
            if answer.status_code == 201:
                orders.append((user, answer.json()["id"]))

        return f"user {user} checks out as {key} with {coupon or 'no coupon'}", checkout
    if kind == "reprice":
        cents = rng.randrange(100, 5000)
        return f"product {product} now costs {cents}", lambda: shop.catalog.patch(
            f"/products/{product}", json={"price_cents": cents}, headers=admin)  # fmt: skip
    if kind == "webhooks":
        how = {"newest_first": rng.random() < 0.5, "repeat": rng.choice((1, 2))}
        return "the provider delivers its events", lambda: shop.provider.post("/webhooks/deliver", json=how)
    owner, order = rng.choice(orders)
    theirs = shop.auth(owner)
    if kind == "pay":
        card = rng.choice(("tok_visa", "tok_visa", "tok_visa", "tok_declined"))
        return f"user {owner} pays order {order} with {card}", lambda: shop.orders.post(
            f"/orders/{order}/pay", json={"card_token": card}, headers=theirs)  # fmt: skip
    if kind == "refund":
        cents, key = rng.choice((200, 400, 800)), f"ticket-{rng.randrange(4)}"
        return f"{cents} cents of order {order} are refunded as {key}", lambda: shop.payments.post(
            "/refunds", json={"order_id": order, "amount_cents": cents}, headers={**admin, "Idempotency-Key": key})  # fmt: skip
    who = admin if kind == "ship" else theirs
    return f"order {order}: {kind}", lambda: shop.orders.post(f"/orders/{order}/{kind}", headers=who)


def _frames(stack: str) -> list[str]:
    """The shop's own lines of a traceback, the innermost first."""
    return [f"{path}:{line}" for path, line in re.findall(r'/(app/[^"]+)", line (\d+)', stack)][::-1][:4]


async def _stale_answers(shop) -> list[dict]:
    """What the API shows, compared with what is stored: a cache that missed a change shows up here."""
    wrong = []

    def differ(rule: str, service: str, detail: str) -> None:
        wrong.append({"rule": rule, "service": service, "detail": detail})

    for user in USERS:
        stored = {r["id"]: (r["status"], r["total_cents"], r["lines"]) for r in await shop.db.fetch(
            "SELECT id, status, total_cents, (SELECT count(*) FROM order_lines WHERE order_id = o.id) AS lines FROM orders o WHERE user_id = $1",
            user)}  # fmt: skip
        answer = (await shop.orders.get("/orders", params={"limit": 100}, headers=shop.auth(user))).json()
        shown = {o["id"]: (o["status"], o["total_cents"], len(o["lines"])) for o in answer["items"]}
        if shown != stored:
            differ("The order list shows what is stored", "orders", f"user {user}: shown {shown}, stored {stored}")
        bought = [cents for status, cents, _ in stored.values() if status in ("paid", "shipped", "delivered")]
        summary = (await shop.orders.get("/account/summary", headers=shop.auth(user))).json()
        if (summary["orders"], summary["spent_cents"]) != (len(bought), sum(bought)):
            differ("The account summary shows what is stored", "orders", f"user {user}: shown {summary}, stored {len(bought)}, {sum(bought)}")
    for product in PRODUCTS:
        stored = await shop.db.fetchval("SELECT price_cents FROM products WHERE id = $1", product)
        shown = (await shop.catalog.get(f"/products/{product}")).json()["price_cents"]
        if shown != stored:
            differ("The product page shows what is stored", "catalog", f"product {product}: shown {shown}, stored {stored}")
    return wrong


def _held_connections(shop) -> list[dict]:
    """At rest every pool has all of its connections back. A missing one will never return, and a few of those stop a service."""
    wrong = []
    for name, transport in shop.network.apps.items():
        pool = transport.app.state.db.pool
        if held := pool.get_size() - pool.get_idle_size():
            wrong.append({"rule": "Every database connection is handed back", "service": name.partition("-")[0],
                          "detail": f"{held} of {pool.get_size()} connections are still in use at rest"})  # fmt: skip
    return wrong


async def fuzz(request: dict) -> dict:
    """Random customers and staff, in bursts that overlap, against two instances of each service. One sequence per seed."""
    found: dict[str, dict] = {}
    async with running_shop() as shop:
        await _balance(shop)
        for seed in request["seeds"]:
            rng, orders, steps = random.Random(seed), [], []  # noqa: S311
            await shop.reset()
            for _ in range(14):
                if rng.random() < 0.25:
                    mode = {"mode": rng.choice(("error", "lost")), "times": 1, "hang_s": 0.4}
                    await shop.provider.post("/control", json=mode)
                    steps.append(f"the provider fails once ({mode['mode']})")
                burst = [_write(rng, shop, orders) for _ in range(rng.randint(1, 5))]
                steps.append(" and at the same time ".join(what for what, _ in burst))
                await asyncio.gather(*(do() for _, do in burst))
                # Reads fill the caches between the changes, never during one: a short overlap is allowed to be stale.
                if rng.random() < 0.5:
                    await _stale_answers(shop)
            # Let everything that was interrupted finish before judging.
            await shop.provider.post("/control", json={"mode": "ok"})
            for row in await shop.db.fetch("SELECT id, user_id FROM orders WHERE status = 'cancelling'"):
                await shop.orders.post(f"/orders/{row['id']}/cancel", headers=shop.auth(row["user_id"]))
            for _ in range(2):
                await shop.provider.post("/webhooks/deliver", json={})
            wrong = _held_connections(shop) + await violations(shop.db) + await _stale_answers(shop)
            wrong += [{"rule": "No request ends in an internal error", "service": r["service"],
                       "detail": f"{r['route']}: {r['exc_type']}: {r['exc']} at {' < '.join(_frames(r['stack']))}"}
                      for r in shop.logs if r["msg"] == "unhandled_error"]  # fmt: skip
            for violation in wrong:
                found.setdefault(violation["rule"], {**violation, "steps": f"seed {seed}: " + "; ".join(steps[-6:])})
    return {"sequences": len(request["seeds"]), "violations": list(found.values())}


PROBES = {"observe": observe, "replay": replay, "load": load, "fuzz": fuzz}


if __name__ == "__main__":
    asked = json.loads(Path(sys.argv[1]).read_text())
    answer = asyncio.run(PROBES[asked["probe"]](asked))
    Path(sys.argv[2]).write_text(json.dumps(answer, default=str))
