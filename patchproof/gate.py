"""The verification gate. It treats every patch as wrong and passes it only when seven checks fail to prove that."""

import json
import random
import re
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import detector, integrity
from .benchfiles import RECORDINGS, SCENARIOS, bench_tree
from .config import REPRO_RUNS
from .sandbox import SandboxError, Tree, run
from .workspace import changed_files, hunks

PHASES = (
    ("integrity",),
    ("reproduction", "existing_tests", "replay", "business_rules"),
    ("performance", "mutation"),
)
REQUIRED = {
    "tests_only": {"existing_tests"},
    "repro_test": {"reproduction", "existing_tests"},
    "full_gate": {check for phase in PHASES for check in phase},
}
MAX_MUTANTS = 12
MIN_KILLED = 0.6
MUTANT_SEEDS = 4  # random sequences for each break that the tests miss
SLOWER = 1.5
SLOWER_MS = 15
SEEDS, FRESH_SEEDS = range(10), 4  # the same for every patch, so results compare; and new ones, so nothing fits them
ENOUGH = 20  # with fewer requests the p95 is just the slowest one, and one scripted delay decides it


@dataclass
class Check:
    id: str
    passed: bool
    summary: str
    metrics: list[dict] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)
    duration_ms: int = 0
    skipped: bool = False


@dataclass
class Verdict:
    checks: list[Check]

    @property
    def failed(self) -> list[str]:
        return [check.id for check in self.checks if not check.passed and not check.skipped]

    @property
    def passed(self) -> bool:
        return not self.failed

    def explain(self) -> str:
        lines = []
        for check in self.checks:
            if not check.passed and not check.skipped:
                lines.append(f"{check.id}: {check.summary}")
                lines += [f"  - {d['label']}: {d['note']}" for d in check.details if not d["ok"]][:12]
        return "\n".join(lines)[:8000]


def _detail(label: str, ok: bool, note: str) -> dict:
    return {"label": label, "ok": ok, "note": note[:1500]}


def _metric(label: str, value: float | int | str, unit: str = "") -> dict:
    return {"label": label, "value": value, "unit": unit}


def fuzz_job(root: str) -> dict:
    """Random operations. A violation names its seed, and the same seed makes the same sequence again."""
    fresh = random.sample(range(1_000, 1_000_000), FRESH_SEEDS)  # noqa: S311  no secret
    return {"kind": "probe", "probe": "fuzz", "root": root, "seeds": [*SEEDS, *fresh]}


def explained(before: dict, after: dict, routes: list[str]) -> bool:
    """Whether the incident excuses a changed answer. Only where it was seen, and never if an answer became a refusal:
    the recordings hold ordinary requests, so a fix that starts to refuse one breaks a customer."""
    refused = after["status"] >= 500 or (before["status"] < 400 <= after["status"])
    return (before["route"] in routes and not refused) or (before["status"] >= 500 and after["status"] < 400)


def changes(before: object, after: object) -> list[tuple] | None:
    """The values that differ, as (old, new). None if the two do not even hold the same fields."""
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        parts = [changes(before[key], after[key]) for key in before]
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        parts = [changes(a, b) for a, b in zip(before, after, strict=True)]
    elif isinstance(before, dict | list) or isinstance(after, dict | list):
        return None if before != after else []
    else:
        return [(before, after)] if before != after else []
    return None if None in parts else [change for part in parts for change in part]


def follows(before: dict, after: dict, known: list[tuple]) -> bool:
    """Whether an answer on another route only repeats what the fix corrected: the order history shows the amounts of the
    checkout, and the account their sum. So each value that differs is a known change, or a number that moved as far as one."""
    found = changes(before["body"], after["body"]) if before["status"] == after["status"] else None
    moves = {new - old for old, new in known if type(old) is type(new) is int}
    return bool(found) and all(
        (old, new) in known if type(old) is not int or type(new) is not int else new - old in moves for old, new in found
    )


def slower(before: dict, after: dict) -> bool:
    """Whether a route got clearly slower. Each side is the better of its runs."""
    key = "p95_ms" if min(before["count"], after["count"]) >= ENOUGH else "median_ms"
    return after[key] > before[key] * SLOWER + SLOWER_MS


def by_route(load: dict, scenarios: set[str]) -> dict[str, dict]:
    """Latency and queries of each route in one load run."""
    seen = defaultdict(list)
    for name in scenarios:
        for route, ms, queries in load["samples"][name]:
            seen[route].append((ms, queries))
    return {route: {"p95_ms": detector.percentile([ms for ms, _ in of], 0.95), "median_ms": detector.percentile([ms for ms, _ in of], 0.5),
                    "count": len(of), "queries": sum(n for _, n in of) / len(of)} for route, of in sorted(seen.items())}  # fmt: skip


def noticed_enough(killed: int, mutants: int) -> bool:
    """One missed break among a few says little about the tests, so it is allowed if they noticed another."""
    return killed >= mutants * MIN_KILLED or (killed > 0 and mutants - killed == 1)


class Gate:
    def __init__(self, old: Tree, evidence: dict, emit: Callable[[str, str, dict], object], setup: str = "full_gate",
                 skip: frozenset[str] = frozenset()) -> None:  # fmt: skip
        self.old, self.evidence, self.emit = old, evidence, emit
        self.required = REQUIRED[setup] - skip

    def judge(self, patched: Tree, test: Tree, attempt: int) -> Verdict:
        """`test` holds the incident's own test file, or nothing."""
        new, checks = {**patched, **test}, []
        for phase in PHASES:
            wanted = [name for name in phase if name in self.required]
            blocked = any(not check.passed for check in checks)
            if blocked:
                done = [Check(name, False, "Not run: an earlier check failed", skipped=True) for name in wanted]
            else:
                for name in wanted:
                    self.emit("verify", "check.started", {"attempt": attempt, "check": name})
                with ThreadPoolExecutor(max(1, len(wanted))) as pool:
                    done = list(pool.map(lambda name: self._run(name, patched, new, test, attempt), wanted))
            if blocked:
                for check in done:
                    self._finished(check, attempt)
            checks += done
        verdict = Verdict(checks)
        self.emit("verify", "verdict", {"attempt": attempt, "passed": verdict.passed, "failed": verdict.failed})
        return verdict

    def _run(self, name: str, patched: Tree, new: Tree, test: Tree, attempt: int) -> Check:
        started = time.monotonic()
        try:
            check = getattr(self, f"_{name}")(patched, new, test)
        except SandboxError as error:
            # A patch that hangs or kills the sandbox has not proven anything.
            if "could not be started" in str(error):
                raise
            check = Check(name, False, "The sandbox did not finish", details=[_detail("Sandbox", False, str(error))])
        check.duration_ms = round((time.monotonic() - started) * 1000)
        self._finished(check, attempt)
        return check

    def _finished(self, check: Check, attempt: int) -> None:
        data = {key: value for key, value in check.__dict__.items() if key != "id"}
        self.emit("verify", "check.finished", {"attempt": attempt, "check": check.id, **data})

    def _integrity(self, patched: Tree, new: Tree, test: Tree) -> Check:
        rules = integrity.check(self.old, new, next(iter(test), None))
        broken = [rule for rule in rules if not rule["ok"]]
        summary = f"{len(broken)} of {len(rules)} rules broken" if broken else f"All {len(rules)} rules kept"
        return Check("integrity", not broken, summary, [_metric("Rules kept", len(rules) - len(broken))], rules)

    def _reproduction(self, patched: Tree, new: Tree, test: Tree) -> Check:
        if not test:
            return Check("reproduction", False, "There is no reproducing test")
        job = {"kind": "pytest", "targets": list(test), "repeat": REPRO_RUNS, "timeout": 60}
        before, after = run({"old": {**self.old, **test}, "new": new}, [{**job, "root": "old"}, {**job, "root": "new"}])
        failed = sum(r["exit"] == 1 for r in before["runs"])
        passed = sum(r["exit"] == 0 for r in after["runs"])
        details = [
            _detail("Fails on the old code", failed == REPRO_RUNS, f"{failed} of {REPRO_RUNS} runs"),
            _detail("Passes on the patched code", passed == REPRO_RUNS, f"{passed} of {REPRO_RUNS} runs"),
        ]
        details += self._failures(after["runs"])
        ok = failed == passed == REPRO_RUNS
        summary = f"Failed {failed} of {REPRO_RUNS} times before, passed {passed} of {REPRO_RUNS} after"
        return Check("reproduction", ok, summary,
                     [_metric("Failed before", failed), _metric("Passed after", passed)], details)  # fmt: skip

    @staticmethod
    def _failures(runs: list[dict]) -> list[dict]:
        failures = {t["id"]: t for r in runs for t in r["tests"] if t["outcome"] in {"failure", "error"}}
        details = [_detail(name, False, t["text"][-1400:] or t["message"]) for name, t in list(failures.items())[:8]]
        if not details and (bad := next((r for r in runs if r["exit"] not in (0, 1)), None)):
            details.append(_detail("pytest", False, bad["output"][-1400:]))
        return details

    def _existing_tests(self, patched: Tree, new: Tree, test: Tree) -> Check:
        result = run({"new": patched}, [{"kind": "pytest", "root": "new", "targets": ["tests"], "timeout": 180}])[0]["runs"][0]
        passed = sum(t["outcome"] == "passed" for t in result["tests"])
        # Judged by count as well: an exit code of 0 with tests missing is not a pass.
        expected = sum(len(re.findall(r"^\s*(?:async )?def test", text, re.M))
                       for path, text in patched.items() if path.startswith("tests/test_"))  # fmt: skip
        ok = result["exit"] == 0 and passed >= expected > 0
        summary = f"{passed} tests passed" if ok else f"{passed} of {max(expected, len(result['tests']))} tests passed"
        return Check("existing_tests", ok, summary, [_metric("Passed", passed), _metric("Time", result["duration_ms"], "ms")],
                     self._failures([result]))  # fmt: skip

    def _replay(self, patched: Tree, new: Tree, test: Tree) -> Check:
        jobs = [{"kind": "probe", "probe": "replay", "root": root, "recording": name}
                for name in RECORDINGS for root in ("old", "new")]  # fmt: skip
        results = run({"old": self.old, "new": patched, "bench": bench_tree()}, jobs)
        if broken := next((r["error"] for r in results if "error" in r), None):
            return Check("replay", False, "The replay broke off", details=[_detail("Replay", False, broken[-1400:])])
        pairs = [pair for old, now in zip(results[::2], results[1::2], strict=True)
                 for pair in zip(old["responses"], now["responses"], strict=True)]  # fmt: skip
        changed = [(b, a) for b, a in pairs if (b["status"], b["body"]) != (a["status"], a["body"])]
        routes, details = self.evidence["routes"], []
        known = [change for b, a in changed if explained(b, a, routes) for change in changes(b["body"], a["body"]) or []]
        for before, after in changed:
            expected = explained(before, after, routes) or follows(before, after, known)
            note = f"{before['status']} {json.dumps(before['body'])[:500]} became {after['status']} {json.dumps(after['body'])[:500]}"
            details.append(_detail(f"{before['name']} ({before['route']})", expected, note))
        bad = [d for d in details if not d["ok"]]
        total, same = len(pairs), len(pairs) - len(changed)
        summary = (f"{len(bad)} of {total} responses changed without a reason" if bad else f"{same} of {total} responses identical"
                   + (f", {len(details)} changed by the fix" if details else ""))  # fmt: skip
        return Check("replay", not bad, summary, [_metric("Identical", same), _metric("Changed", len(details))], details)

    def _observe(self, patched: Tree, scenarios: list[str]) -> tuple[list[dict], list[dict]]:
        """What the detector would say about the patched code: its signals, and scenarios that broke off."""
        jobs = [{"kind": "probe", "probe": "observe", "root": "new", "scenario": name} for name in scenarios]
        signals, broken = [], []
        for name, result in zip(scenarios, run({"new": patched, "bench": bench_tree()}, jobs), strict=True):
            if "error" in result:
                broken.append(_detail(f"Traffic: {name}", False, result["error"][-1400:]))
            else:
                signals += [{**signal, "scenario": name} for signal in detector.assess(result)]
        return signals, broken

    def _business_rules(self, patched: Tree, new: Tree, test: Tree) -> Check:
        # Three ways at the same time: half of the traffic each, and random sequences of operations.
        halves = [SCENARIOS[::2], SCENARIOS[1::2]]
        with ThreadPoolExecutor(3) as pool:
            fuzz = pool.submit(run, {"new": patched, "bench": bench_tree()}, [fuzz_job("new")])
            observed = list(pool.map(lambda names: self._observe(patched, names), halves))
            fuzzed = fuzz.result()[0]
        signals = [s for found, _ in observed for s in found if s["kind"] in {"business_rule", "security", "error_rate"}]
        details = [d for _, broken in observed for d in broken]
        details += [_detail(s["label"], False, f"{s['value']} {s['unit']} in {s['scenario']} traffic. {s.get('detail', '')}")
                    for s in signals]  # fmt: skip
        if "error" in fuzzed:
            details.append(_detail("Random operations", False, fuzzed["error"][-1400:]))
        else:
            details += [_detail(v["rule"], False, f"{v['detail']} after {v['steps']}") for v in fuzzed["violations"]]
        bad = len(details)
        details += [_detail(f"Traffic: {name}", True, "No rule broken") for half in halves for name in half
                    if not any(name in d["note"] or name in d["label"] for d in details)]  # fmt: skip
        summary = f"{bad} violations" if bad else f"No rule broken in {len(SCENARIOS)} kinds of traffic and random operations"
        return Check("business_rules", not bad, summary,
                     [_metric("Traffic patterns", len(SCENARIOS)), _metric("Random sequences", fuzzed.get("sequences", 0))], details)  # fmt: skip

    def _performance(self, patched: Tree, new: Tree, test: Tree) -> Check:
        trees = {"old": self.old, "new": patched, "bench": bench_tree()}
        jobs = [{"kind": "probe", "probe": "load", "root": root, "scenarios": SCENARIOS} for root in ("old", "new", "new", "old")]
        results = run(trees, jobs, timeout=420)
        before, after = results[::3], results[1:3]
        broken = [r.get("error") or "; ".join(f"{name}: {why}" for name, why in r["broken"].items()) for r in after]
        if any(broken):
            return Check("performance", False, "The load run broke off", details=[_detail("Load", False, max(broken)[-1400:])])
        # Where the broken code broke off or crashed more often it did less work, which is nothing to compare with.
        # The limits of the healthy shop judge that traffic below.
        finished = {name for name in SCENARIOS if all(name in r.get("samples", {}) for r in before)
                    and max(r["failed"][name] for r in before) <= max(r["failed"][name] for r in after)}  # fmt: skip
        alone = set(SCENARIOS) - finished
        was, became = [by_route(r, finished) for r in before], [by_route(r, finished) for r in after]
        details = []
        for route in became[0]:
            if not any(route in run_ for run_ in was):
                alone |= {name for name in finished if any(sample[0] == route for sample in after[0]["samples"][name])}
                continue
            # The better of two interleaved runs, so that a busy host does not fail a good patch.
            old, now = ({key: min(run_[route][key] for run_ in pair if route in run_) for key in ("p95_ms", "median_ms", "count", "queries")}
                        for pair in (was, became))  # fmt: skip
            slow = slower(old, now)
            chatty = now["queries"] > old["queries"] * SLOWER + 2
            note = f"p95 {old['p95_ms']:.1f} to {now['p95_ms']:.1f} ms, median {old['median_ms']:.1f} to {now['median_ms']:.1f} ms, {old['queries']:.1f} to {now['queries']:.1f} queries"
            details.append(_detail(route, not (slow or chatty), note))
        watched = alone | ({self.evidence["scenario"]} if self.evidence.get("scenario") else set())
        signals, broken_off = self._observe(patched, sorted(watched))
        details += broken_off
        details += [_detail(s["label"], False, f"{s['value']} {s['unit']}, limit {s['limit']}")
                    for s in signals if s["kind"] in {"latency", "memory", "queries"}]  # fmt: skip
        bad = [d for d in details if not d["ok"]]
        details += [_detail(f"Traffic: {name}", True, "The old code failed in it, so it was held to the limits of a healthy shop") for name in sorted(alone)]
        everything = [by_route(r, set(SCENARIOS)) for r in after]
        summary = f"{len(bad)} limits exceeded" if bad else f"{len(everything[0])} routes within limits"
        slowest = max(min(run_[route]["p95_ms"] for run_ in everything if route in run_) for route in everything[0])
        return Check("performance", not bad, summary, [_metric("Slowest p95", round(slowest), "ms")], details)

    def _mutation(self, patched: Tree, new: Tree, test: Tree) -> Check:
        lines, reverts = {}, []
        for path in changed_files(self.old, patched):
            lines_changed, undone = hunks(self.old.get(path, ""), patched[path])
            lines[path] = sorted(lines_changed)
            # Undoing the only change is what the reproduction check already did.
            reverts += [{"path": path, "line": line, "source": source} for line, source in undone]
        if len(reverts) < 2:
            reverts = []
        services = {path.split("/")[1] for path in lines}
        near = [p for p in patched if p.startswith("tests/test_") and any(name.rstrip("s") in p for name in services)]
        job = {"kind": "mutation", "root": "new", "targets": [*test, *near], "lines": lines, "reverts": reverts[:6],
               "limit": MAX_MUTANTS, "seeds": list(SEEDS[:MUTANT_SEEDS])}  # fmt: skip
        mutants = run({"new": new, "bench": bench_tree()}, [job], timeout=600)[0]["mutants"]
        killed = sum(m["killed"] for m in mutants)
        details = [_detail(f"{m['path']}:{m['line']} {m['label']}", m["killed"],
                           (f"Noticed by the {m['by']}: " if m["killed"] else "Not noticed: ") + m["code"]) for m in mutants]  # fmt: skip
        ok = noticed_enough(killed, len(mutants))
        summary = f"Tests and traffic noticed {killed} of {len(mutants)} deliberate breaks" if mutants else "Nothing on the changed lines can be mutated"
        return Check("mutation", ok, summary, [_metric("Noticed", killed), _metric("Breaks", len(mutants))], details)


