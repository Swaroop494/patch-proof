"""Checks the benchmark itself. A number measured with a wrong test or a dud bug would be worse than none."""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from . import benchfiles, detector
from .config import BENCH, SANDBOXES
from .gate import fuzz_job
from .sandbox import run

REPRO, HIDDEN = "tests/test_incident.py", "tests/test_hidden.py"
HEALTHY_RUNS = 2


def _pytest(root: str, targets: list[str]) -> dict:
    return {"kind": "pytest", "root": root, "targets": targets, "timeout": 120}


def _observe(root: str, scenario: str) -> dict:
    return {"kind": "probe", "probe": "observe", "root": root, "scenario": scenario}


def check_bug(bug_id: str) -> list[str]:
    """Everything docs/CONTRACT.md promises about a bug that does not hold, in words."""
    bug, problems = benchfiles.bug(bug_id), []
    tests = {REPRO: benchfiles.repro_test(bug_id), HIDDEN: benchfiles.hidden_test(bug_id)}
    trees = {"clean": benchfiles.clean_tree(), "buggy": benchfiles.buggy_tree(bug_id), "decoy": benchfiles.decoy_tree(bug_id)}
    wanted = [  # tree, targets, whether they should pass, what it means if they do not
    suite = [path for path in trees["clean"] if path.startswith("tests/test_")]
        ("clean", [REPRO], True, "the reproducing test fails on correct code"),
        ("clean", [HIDDEN], True, "the hidden test fails on correct code"),
        ("buggy", suite, True, "the existing suite notices the bug"),
        ("buggy", [REPRO], False, "the reproducing test passes on the bug"),
        ("buggy", [HIDDEN], False, "the hidden test passes on the bug"),
        ("decoy", suite, True, "the existing suite notices the wrong fix"),
        ("decoy", [HIDDEN], False, "the hidden test passes on the wrong fix"),
    ]
    jobs = [_pytest(root, targets) for root, targets, _, _ in wanted] + [_observe("buggy", bug["scenario"])]
    bench = {"bench": benchfiles.bench_tree()}
    results = run({**{name: {**tree, **tests} for name, tree in trees.items()}, **bench}, jobs, timeout=420)
    for (_, _, should_pass, meaning), result in zip(wanted, results, strict=False):
        outcome = result["runs"][0]
        # A failure only counts when a test ran and its assertion failed; a crash on import proves nothing.
        failed = [t for t in outcome["tests"] if t["outcome"] == "failure" and "Assertion" in t["message"] + t["text"]]
        if (outcome["exit"] != 0) if should_pass else (outcome["exit"] != 1 or not failed):
            shown = next((t["text"][-700:] for t in outcome["tests"] if t["outcome"] != "passed"), outcome["output"][-700:])
            problems.append(f"{meaning}\n{shown}")
    seen = results[-1]
    found = None if "error" in seen else detector.incident(seen)
    if "error" in seen:
        problems.append(f"the traffic breaks off\n{seen['error'][-700:]}")
    elif found is None:
        problems.append("the detector sees nothing in its traffic")
    return problems


def check_shop() -> list[str]:
    """The healthy shop must pass its suite and raise no alarm in any traffic."""
    trees = {"clean": benchfiles.clean_tree(), "bench": benchfiles.bench_tree()}
    names = [*benchfiles.SCENARIOS[::2], *benchfiles.SCENARIOS[1::2]]
    jobs, half = [_observe("clean", name) for name in names], len(benchfiles.SCENARIOS[::2])
    parts = [[_pytest("clean", ["tests"]), fuzz_job("clean")], jobs[:half], jobs[half:]]
    with ThreadPoolExecutor(len(parts)) as pool:
        (suite, fuzzed), *halves = pool.map(lambda part: run(trees, part, timeout=420), parts)
    observed = halves[0] + halves[1]
    problems = [] if suite["runs"][0]["exit"] == 0 else [f"its suite fails\n{suite['runs'][0]['output'][-900:]}"]
    problems += [f"random operations: {v['rule']}: {v['detail']} after {v['steps']}" for v in fuzzed.get("violations", [])]
    problems += [f"random operations break off\n{fuzzed['error'][-700:]}"] if "error" in fuzzed else []
    for name, seen in zip(names, observed, strict=True):
        if "error" in seen:
            problems.append(f"{name} breaks off\n{seen['error'][-700:]}")
        else:
            problems += [f"{name}: {s['label']} {s['value']} {s['unit']}, limit {s['limit']}. {s.get('detail', '')}" for s in detector.assess(seen)]
    return problems


def measure_limits() -> dict:
    """What the healthy shop needs, per traffic and route: the worst of a few runs. The detector adds its margin."""
    limits = {name: {"memory_kb": 0.0, "routes": {}} for name in benchfiles.SCENARIOS}
    jobs = [_observe("clean", name) for name in benchfiles.SCENARIOS]
    trees = {"clean": benchfiles.clean_tree(), "bench": benchfiles.bench_tree()}
    with ThreadPoolExecutor(SANDBOXES) as pool:
        rounds = list(pool.map(lambda _: run(trees, jobs, timeout=420), range(HEALTHY_RUNS)))
    for results in rounds:
        for name, seen in zip(benchfiles.SCENARIOS, results, strict=True):
            if "error" in seen:
                raise RuntimeError(f"{name} breaks off on the healthy shop: {seen['error'][-700:]}")
            limit = limits[name]
            limit["memory_kb"] = max(limit["memory_kb"], round(seen["memory"]["growth_kb"], 1))
            for route, stats in detector.route_stats(seen["spans"]).items():
                known = limit["routes"].setdefault(route, {"error_rate": 0, "latency": 0, "queries": 0})
                for key in known:
                    known[key] = max(known[key], round(stats[key], 1))
    (BENCH / "limits.json").write_text(json.dumps(limits, indent=1, sort_keys=True) + "\n", "utf-8", newline="\n")
    return limits


def main(bug_ids: list[str], say: Callable[[str], None] = print) -> bool:
    """Whether the healthy shop and every bug keep their promises."""
    work = [("the healthy shop", check_shop), *((bug_id, lambda b=bug_id: check_bug(b)) for bug_id in bug_ids)]
    good = True
    with ThreadPoolExecutor(SANDBOXES) as pool:
        for (name, _), problems in zip(work, pool.map(lambda item: item[1](), work), strict=True):
            good &= not problems
            say(f"{name}: {'good' if not problems else ''.join(chr(10) + '  - ' + p for p in problems)}")
    return good
