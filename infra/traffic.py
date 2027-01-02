"""Makes one kind of traffic against the live shop and prints what it left behind, in the shape the detector reads.

    docker compose run --rm traffic shopping
"""

import asyncio
import json
import sys
import time
from collections import defaultdict
from datetime import datetime
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import asyncpg
import httpx
from app.common.settings import Settings
from app.common.tokens import issue
from app.testing import reseed
from invariants import violations
from probes import MAX_RECORDS, charts
from redis.asyncio import Redis

TELEMETRY = Path("/telemetry/otlp.jsonl")
QUIET_S, PATIENCE_S = 2.0, 20.0  # the services send every half second
OWN = {"GET /health", "GET /metrics"}  # asked for by Docker and Prometheus, not by customers


def _size() -> int:
    return TELEMETRY.stat().st_size if TELEMETRY.exists() else 0


def _written(start: int) -> list[dict]:
    """The batches since `start`, or the whole file if it was rotated in between."""
    with TELEMETRY.open("rb") as file:
        file.seek(start if start <= _size() else 0)
        return [json.loads(line) for line in file if line.endswith(b"\n")]


def _attributes(items: list[dict]) -> dict:
    pairs = ((item["key"], *next(iter(item["value"].items()))) for item in items)
    return {key: int(value) if kind == "intValue" else value for key, kind, value in pairs}


def _spans(batches: list[dict], began: int) -> list[tuple[int, dict]]:
    """`(when it ended, span)` in the shape of app/common/telemetry.py, for everything that started after `began`."""
    found = []
    for group in (group for batch in batches for group in batch.get("resourceSpans", [])):
        service = _attributes(group["resource"]["attributes"])["service.name"]
        for span in (span for scope in group["scopeSpans"] for span in scope["spans"]):
            attrs, begin, end = _attributes(span.get("attributes", [])), int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"])
            if begin < began:
                continue
            found.append((end, {
                "trace_id": span["traceId"], "span_id": span["spanId"], "parent_id": span.get("parentSpanId") or None,
                "service": service, "name": span["name"], "route": attrs.pop("http.route", None),
                "status": attrs.get("http.status_code", 500 if span.get("status", {}).get("code") == 2 else None),
                "duration_ms": round((end - begin) / 1e6, 3), "attrs": attrs,
            }))  # fmt: skip
    return sorted(((end, span) for end, span in found if span["route"] not in OWN), key=lambda item: item[0])


def _logs(batches: list[dict], began: int) -> list[dict]:
    records = [json.loads(record["body"]["stringValue"]) for batch in batches for group in batch.get("resourceLogs", [])
               for scope in group["scopeLogs"] for record in scope["logRecords"]]  # fmt: skip
    return [r for r in records if r.get("route") not in OWN and datetime.fromisoformat(r["ts"]).timestamp() * 1e9 >= began]


async def _arrived(start: int, began: int) -> tuple[list[tuple[int, dict]], list[dict]]:
    """Spans and logs of this traffic, once no new span has come for a moment."""
    spans, since, deadline = [], time.monotonic(), time.monotonic() + PATIENCE_S
    while True:
        await asyncio.sleep(0.5)
        batches = _written(start)
        found = _spans(batches, began)
        if len(found) != len(spans):
            spans, since = found, time.monotonic()
        if time.monotonic() > min(since + QUIET_S, deadline):
            return spans, _logs(batches, began)


async def main(scenario: str) -> dict:
    settings = Settings.from_env()
    db = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=2)
    async with db.acquire() as connection:
        await reseed(connection)
    async with Redis.from_url(settings.redis_url) as redis:
        await redis.flushdb()
    clients = {name: httpx.AsyncClient(base_url=f"http://{name}:8000", timeout=30)
               for name in ("catalog", "orders", "inventory", "payments", "provider")}  # fmt: skip
    await clients["provider"].post("/control", json={"mode": "ok"})
    shop = SimpleNamespace(
        settings=settings, db=db, logs=[], **clients,
        auth=lambda user, admin=False, ttl_s=3600: {"Authorization": f"Bearer {issue(user, settings.token_secret, admin, ttl_s)}"},
    )  # fmt: skip
    start, began = _size(), time.time_ns()
    await import_module(f"scenarios.{scenario}").run(shop)
    broken = await violations(db)
    (spans, records), windows = await _arrived(start, began), defaultdict(list)
    for end, span in spans:
        windows[round((end - began) / 1e9, 1)].append(span)
    logs = sorted(records + shop.logs, key=lambda record: datetime.fromisoformat(record["ts"]))
    for client in clients.values():
        await client.aclose()
    await db.close()
    return {"scenario": scenario, "logs": logs[:MAX_RECORDS], "spans": [span for _, span in spans][:MAX_RECORDS],
            "violations": broken, "series": charts(sorted(windows.items())),
            # Which lines keep memory is only visible from inside a process, which is the sandbox's job.
            "memory": {"growth_kb": 0.0, "top": []}}  # fmt: skip


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(sys.argv[1])), default=str))
