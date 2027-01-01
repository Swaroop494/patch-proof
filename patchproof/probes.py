"""Runs inside the sandbox, in a child process next to the shop: makes traffic and reports what happened.

Usage: probes.py request.json answer.json, with the source tree as the working directory.
"""

import asyncio
import gc
import importlib
import json
import re
import sys
import time
import tracemalloc
from collections import defaultdict
from pathlib import Path

from app.testing import running_shop
from invariants import violations

BENCH = Path(__file__).resolve().parent
MAX_RECORDS = 4000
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
    latency, errors, queries = [], [], []
    for (_, a), (t, b) in zip(marks, marks[1:], strict=False):
        window = [s for s in shop.spans[a:b] if s.get("route") and "db_queries" in s["attrs"]]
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


async def load(_request: dict) -> dict:
    """Every scenario once on a warm shop: latency, queries and memory for each route."""
    by_route = defaultdict(list)
    async with running_shop() as shop:
        for name in _request["scenarios"]:
            scenario = importlib.import_module(f"scenarios.{name}")
            await shop.reset()
            shop.spans.clear()
            await scenario.run(shop)
            for span in shop.spans:
                if span.get("route") and "db_queries" in span["attrs"]:
                    by_route[span["route"]].append((span["duration_ms"], span["attrs"]["db_queries"]))
    routes = {}
    for route, seen in sorted(by_route.items()):
        times = sorted(ms for ms, _ in seen)
        routes[route] = {"p95_ms": times[min(len(times) - 1, int(len(times) * 0.95))], "count": len(seen),
                         "queries": sum(n for _, n in seen) / len(seen)}  # fmt: skip
    return {"routes": routes}


PROBES = {"observe": observe, "replay": replay, "load": load}


if __name__ == "__main__":
    asked = json.loads(Path(sys.argv[1]).read_text())
    answer = asyncio.run(PROBES[asked["probe"]](asked))
    Path(sys.argv[2]).write_text(json.dumps(answer, default=str))
