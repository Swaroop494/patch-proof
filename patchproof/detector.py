"""Turns telemetry into signals, and signals into one incident. It knows limits, not bugs."""

import json
from collections import Counter, defaultdict
from functools import cache

from .config import BENCH

# What a healthy shop stays under, unless bench/limits.json has measured more for this traffic and route.
ERROR_RATE = 2.0  # percent of requests answered 5xx
P95_MS = 250.0
QUERIES = 12.0  # per request
MEMORY_KB = 256.0  # kept after the same traffic ran twice
MARGIN = 1.6
LATENCY_MARGIN = 3.0  # time depends on how busy the host is, counts do not

PUBLIC = ("title", "summary", "severity", "service", "signals", "routes", "logs", "spans", "series")
SEVERITY = {"security": "critical", "business_rule": "critical", "error_rate": "high", "memory": "medium",
            "latency": "medium", "queries": "low"}  # fmt: skip
ORDER = list(SEVERITY)
THIRD_PARTY = {"provider"}  # it may fail, and the shop has to cope
GAVE_UP = 499  # the caller stopped waiting; from here on a request failed
KEEP_LOGS, KEEP_SPANS = 300, 400


@cache
def _measured() -> dict:
    path = BENCH / "limits.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def route_stats(spans: list[dict]) -> dict[str, dict]:
    """Error rate, p95 and queries for each route, from the server spans."""
    by_route = defaultdict(list)
    for span in spans:
        if span.get("route") and "db_queries" in span["attrs"]:
            by_route[span["route"]].append(span)
    return {
        route: {
            "service": group[0]["service"], "count": len(group),
            "error_rate": 100 * sum((s["status"] or 0) >= 500 for s in group) / len(group),
            "latency": percentile([s["duration_ms"] for s in group], 0.95),
            "queries": sum(s["attrs"]["db_queries"] for s in group) / len(group),
        }
        for route, group in by_route.items()
    }  # fmt: skip


def assess(observation: dict, healthy: dict | None = None) -> list[dict]:
    """All limits that this observation breaks, worst kind first."""
    healthy = _measured() if healthy is None else healthy
    seen = healthy.get(observation["scenario"], {})
    signals = []

    def signal(kind: str, label: str, value: float | int, limit: float | int, unit: str, **extra: str) -> None:
        signals.append({"kind": kind, "label": label, "value": round(value, 1), "limit": round(limit, 1), "unit": unit, **extra})

    for record in observation["logs"]:
        if record.get("msg") == "security_probe_failed":
            signal("security", f"Security probe failed on {record['route']}", 1, 0, "probes", route=record["route"],
                   service=record["service"], detail=str(record.get("expectation", "")))  # fmt: skip
    rules = defaultdict(list)
    for violation in observation["violations"]:
        rules[violation["rule"], violation["service"], ""].append(violation["detail"])
    for record in observation["logs"]:
        if record.get("msg") == "rule_probe_failed":
            rules[record["expectation"], record["service"], record["route"]].append(str(record.get("detail", "")))
    for (rule, service, route), details in rules.items():
        where = {"route": route} if route else {}
        signal("business_rule", rule, len(details), 0, "violations", service=service, detail="; ".join(details[:3]), **where)
    for route, stats in route_stats(observation["spans"]).items():
        known = seen.get("routes", {}).get(route, {})
        for kind, default, unit, label in (
            ("error_rate", ERROR_RATE, "%", "Errors on"),
            ("latency", P95_MS, "ms", "p95 latency of"),
            ("queries", QUERIES, "per request", "Queries of"),
        ):
            limit = max(default, known.get(kind, 0) * (LATENCY_MARGIN if kind == "latency" else MARGIN))
            if kind == "queries" and known:
                limit = known[kind] * MARGIN + 1
            if stats[kind] > limit:
                signal(kind, f"{label} {route}", stats[kind], limit, unit, route=route, service=stats["service"])
    memory_limit = max(MEMORY_KB, seen.get("memory_kb", 0) * MARGIN)
    if observation["memory"]["growth_kb"] > memory_limit:
        top = observation["memory"]["top"]
        signal("memory", "Memory kept after repeated traffic", observation["memory"]["growth_kb"], memory_limit, "KB",
               service=top[0]["file"].split("/")[1] if top else "",
               detail="; ".join(f"{t['file']}:{t['line']} keeps {t['kb']:.0f} KB" for t in top[:3]))  # fmt: skip
    return sorted(signals, key=lambda s: (ORDER.index(s["kind"]), -s["value"] / (s["limit"] or 1)))


def _origin(spans: list[dict], route: str) -> tuple[str, str] | None:
    """Service and route where failing requests of `route` went wrong first: the deepest server span that failed."""
    by_id = {s.get("span_id"): s for s in spans}
    deepest: dict[str, tuple[int, dict]] = {}
    for span in spans:
        if "db_queries" not in span["attrs"] or (span["status"] or 0) < GAVE_UP or span["service"] in THIRD_PARTY:
            continue
        depth, above = 0, span
        while above:
            if above["route"] == route and "db_queries" in above["attrs"] and depth >= deepest.get(above.get("span_id"), (0,))[0]:
                deepest[above.get("span_id")] = depth, span
            depth, above = depth + 1, by_id.get(above["parent_id"]) if above.get("parent_id") else None
    found = Counter((span["service"], span["route"]) for _, span in deepest.values()).most_common(1)
    return found[0][0] if found else None


def _relevant(items: list[dict], routes: list[str], keep: int) -> list[dict]:
    """Errors first when choosing, then the affected routes; the result stays in time order."""

    def rank(item: dict) -> int:
        bad = item.get("level") in {"WARNING", "ERROR", "CRITICAL"} or (item.get("status") or 0) >= 500
        return 0 if bad else 1 if item.get("route") in routes else 2

    chosen = sorted(range(len(items)), key=lambda i: (rank(items[i]), i))[:keep]
    return [items[i] for i in sorted(chosen)]


def incident(observation: dict, healthy: dict | None = None) -> dict | None:
    """One incident with its evidence, or None when everything is within limits."""
    signals = assess(observation, healthy)
    if not signals:
        return None
    lead = signals[0]
    routes = list(dict.fromkeys(s["route"] for s in signals if s.get("route")))
    if lead["kind"] == "error_rate" and (origin := _origin(observation["spans"], lead["route"])) and origin[1] != lead["route"]:
        # The customer sees the caller fail. The one to repair is the service it waited for.
        lead = signals[0] = {**lead, "service": origin[0], "detail": f"They start in {origin[1]} of {origin[0]}."}
        routes = list(dict.fromkeys([*routes, origin[1]]))
    # A broken rule names no route, so every route that writes and was used may have caused it.
    if any(s["kind"] in {"business_rule", "memory"} for s in signals):
        used = route_stats(observation["spans"])
        routes += [r for r in used if r not in routes and (lead["kind"] == "memory" or not r.startswith("GET "))]
    summary = f"{lead['label']}: {lead['value']} {lead['unit']}, the limit is {lead['limit']}."
    if lead.get("detail"):
        summary += f" {lead['detail']}"
    if len(signals) > 1:
        summary += f" {len(signals) - 1} more signal{'s' * (len(signals) > 2)}."
    return {
        "title": lead["label"], "summary": summary, "severity": SEVERITY[lead["kind"]],
        "service": lead.get("service") or "shop", "signals": signals, "routes": routes,
        "logs": _relevant(observation["logs"], routes, KEEP_LOGS),
        "spans": _relevant(observation["spans"], routes, KEEP_SPANS), "series": observation["series"],
    }  # fmt: skip
