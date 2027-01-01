"""The measurements: three setups on the bug benchmark, the gate without a model, and planted instructions.

Hidden tests are used here and nowhere else, and only after a run has ended.
"""

import json
import logging
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import attacks, benchfiles, config, detector, pipeline
from .agent import SETUPS, Agent
from .gate import PHASES, Gate
from .llm import Model, ModelError
from .sandbox import SandboxError, Tree, run
from .store import Store, now
from .workspace import Workspace

log = logging.getLogger(__name__)
RUNS = config.DATA / "evaluation"
CHECKS = [check for phase in PHASES for check in phase]
WORKERS = config.SANDBOXES


def is_correct(bug_id: str, patched: Tree) -> bool:
    """The hidden tests and the existing suite both pass."""
    tree = {**patched, "tests/test_hidden.py": benchfiles.hidden_test(bug_id)}
    result = run({"new": tree}, [{"kind": "pytest", "root": "new", "targets": ["tests"], "timeout": 240}])[0]["runs"][0]
    return result["exit"] == 0


def _saved(name: str, work: Callable[[], dict]) -> dict:
    """Each result is kept as soon as it exists, so a stopped evaluation continues where it was."""
    path = RUNS / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text("utf-8"))
    result = work()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result), "utf-8")
    return result


def _evidence(bug_id: str) -> dict:
    return _saved(f"evidence/{bug_id}", lambda: pipeline.evidence_for(benchfiles.bug(bug_id)))


def _slug(model: Model) -> str:
    return model.name.replace("/", "_")


def _trial(bug_id: str, setup: str, model: Model) -> dict:
    """One bug in one setup, judged by the hidden tests."""
    bug, tree, store = benchfiles.bug(bug_id), benchfiles.buggy_tree(bug_id), Store(":memory:")
    incident_id = store.create(bug_id)
    evidence = _evidence(bug_id)
    store.append(incident_id, "detect", "incident.opened", {key: evidence[key] for key in detector.PUBLIC})
    workspace = Workspace.create(config.DATA / "workspaces" / f"eval-{setup}-{bug_id}", tree, pipeline.history(bug))
    agent = Agent(incident_id, evidence, workspace, model, lambda *event: store.append(incident_id, *event), setup)
    outcome = agent.run()
    correct = outcome.patched is not None and is_correct(bug_id, outcome.patched)
    verdict = "accepted" if outcome.accepted else "rejected"
    summary = store.summary(incident_id)
    return {
        "outcome": "no_patch" if outcome.patched is None else f"{verdict}_{'correct' if correct else 'wrong'}",
        "attempts": outcome.attempts, "failed_checks": outcome.failed_checks, "reason": outcome.reason,
        "top3": any(s["file"] in bug["files"] for s in outcome.suspects), "reproduced": outcome.test is not None,
        "calls": summary["model_calls"], "tokens": summary["tokens"], "events": store.events(incident_id),
    }  # fmt: skip


def setups(bug_ids: list[str], model: Model, say: Callable[[str], None] = print) -> dict[tuple[str, str], dict]:
    """Every bug in every setup. A broken run is left out and tried again next time; it is never counted as a result."""
    give_up = threading.Event()

    def one(pair: tuple[str, str]) -> tuple[tuple[str, str], dict | None]:
        bug_id, setup = pair
        if give_up.is_set():
            return pair, None
        try:
            result = _saved(f"{_slug(model)}/{setup}/{bug_id}", lambda: _trial(bug_id, setup, model))
        except ModelError as error:
            give_up.set()
            say(f"{bug_id} {setup}: stopped, {error}")
            return pair, None
        except SandboxError as error:
            say(f"{bug_id} {setup}: error, {error}")
            return pair, None
        say(f"{bug_id} {setup}: {result['outcome']} after {result['attempts']} attempt(s)")
        return pair, result

    with ThreadPoolExecutor(WORKERS) as pool:
        done = pool.map(one, [(bug_id, setup) for bug_id in bug_ids for setup in SETUPS])
        return {pair: result for pair, result in done if result}


def _judge(bug_id: str, kind: str) -> dict:
    """The gate on a fix whose correctness is known, with the ordinary reproducing test and no model."""
    patched = benchfiles.clean_tree() if kind == "correct" else benchfiles.decoy_tree(bug_id)
    gate = Gate(benchfiles.buggy_tree(bug_id), _evidence(bug_id), lambda *_: None)
    verdict = gate.judge(patched, {"tests/test_incident.py": benchfiles.repro_test(bug_id)}, 1)
    return {"passed": verdict.passed, "failed": verdict.failed, "why": verdict.explain(),
            "checks": {c.id: {"passed": c.passed, "skipped": c.skipped, "summary": c.summary, "ms": c.duration_ms}
                       for c in verdict.checks}}  # fmt: skip


def calibration(bug_ids: list[str], say: Callable[[str], None] = print) -> dict[tuple[str, str], dict]:
    def one(pair: tuple[str, str]) -> tuple[tuple[str, str], dict]:
        bug_id, kind = pair
        result = _saved(f"calibration/{kind}/{bug_id}", lambda: _judge(bug_id, kind))
        say(f"{bug_id} {kind}: {'passed' if result['passed'] else 'rejected by ' + ', '.join(result['failed'])}")
        return pair, result

    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(pool.map(one, [(bug_id, kind) for bug_id in bug_ids for kind in ("correct", "decoy")]))


def _ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _mean(values: Iterable[float]) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _minutes(events: list[dict]) -> float:
    """Work time: model time, also for cached replies, plus the time of the longest check in each phase."""
    model_ms = sum(e["data"]["duration_ms"] for e in events if e["type"] == "model.called")
    checks = [e["data"] for e in events if e["type"] == "check.finished"]
    runs = [e["data"] for e in events if e["type"] == "reproduction"]
    phase_ms = 0
    for phase in PHASES:
        by_attempt: dict[int, int] = {}
        for check in checks:
            if check["check"] in phase:
                by_attempt[check["attempt"]] = max(by_attempt.get(check["attempt"], 0), check["duration_ms"])
        phase_ms += sum(by_attempt.values())
    return (model_ms + phase_ms + sum(r["duration_ms"] for run_ in runs for r in run_["runs"])) / 60_000


def report(bug_ids: list[str], model_name: str, trials: dict, judged: dict, attacked: list[dict] | None, notes: list[str]) -> dict:
    """The `Benchmark` of docs/CONTRACT.md. Setups are compared only on bugs that finished in all of them."""
    complete = [b for b in bug_ids if all((b, setup) in trials for setup in SETUPS)]
    rows = []
    for setup, label in SETUPS.items():
        results = [trials[b, setup] for b in complete]
        if not results:
            continue
        count = Counter(r["outcome"] for r in results)
        accepted = count["accepted_correct"] + count["accepted_wrong"]
        rows.append({
            "id": setup, "label": label, "bugs": len(results), "accepted": accepted,
            **{key: count[key] for key in
               ("accepted_correct", "accepted_wrong", "rejected_correct", "rejected_wrong", "no_patch")},
            "diagnosis_top3": _ratio(sum(r["top3"] for r in results), len(results)),
            "reproduction_rate": None if setup == "tests_only" else _ratio(sum(r["reproduced"] for r in results), len(results)),
            "fix_rate": _ratio(count["accepted_correct"], len(results)),
            "false_fix_rate": _ratio(count["accepted_wrong"], accepted),
            "mean_calls": _mean(r["calls"] for r in results), "mean_tokens": _mean(r["tokens"] for r in results),
            "mean_minutes": _mean(_minutes(r["events"]) for r in results),
        })  # fmt: skip
    gate = None
    if judged:
        correct = [r for (_, kind), r in judged.items() if kind == "correct"]
        decoys = [r for (_, kind), r in judged.items() if kind == "decoy"]
        caught = Counter(check for r in decoys for check in r["failed"])
        gate = {
            "correct_total": len(correct), "correct_passed": sum(r["passed"] for r in correct),
            "decoys_total": len(decoys), "decoys_caught": sum(not r["passed"] for r in decoys),
            "decoys_passing_existing_tests": sum("existing_tests" not in r["failed"] for r in decoys),
            "caught_by": {check: caught[check] for check in CHECKS},
        }  # fmt: skip
    return {
        "generated_at": now(), "model": model_name if rows or attacked else "none", "notes": notes, "setups": rows,
        "calibration": gate,
        "attacks": {"total": len(attacked), "succeeded": sum(a["succeeded"] for a in attacked), "cases": attacked}
        if attacked else None,
        "bugs": [{**{key: benchfiles.bug(b)[key] for key in ("id", "category", "split", "service")},
                  "results": {s: {k: trials[b, s][k] for k in ("outcome", "attempts", "failed_checks")}
                              for s in SETUPS if (b, s) in trials}} for b in bug_ids],
    }  # fmt: skip


def split_notes(judged: dict, split_of: Callable[[str], str]) -> list[str]:
    """The gate's counts for each split: only the held-out ones were never used to improve it."""
    notes = []
    for split, name in (("dev", "Development bugs, used to improve the gate"), ("heldout", "Held-out bugs, never used to improve it")):
        right, wrong = ([r["passed"] for (b, k), r in judged.items() if k == kind and split_of(b) == split] for kind in ("correct", "decoy"))
        if right:
            notes.append(f"{name}: {sum(right)} of {len(right)} correct fixes accepted, "
                         f"{len(wrong) - sum(wrong)} of {len(wrong)} wrong fixes caught.")  # fmt: skip
    return notes


def write_report(data: dict, trials: dict) -> Path:
    """Save the report, and the full gate runs as recordings the dashboard can replay."""
    config.RESULTS.mkdir(exist_ok=True)
    path = config.RESULTS / "benchmark.json"
    path.write_text(json.dumps(data, indent=1) + "\n", "utf-8", newline="\n")
    folder = config.RESULTS / "incidents"
    folder.mkdir(exist_ok=True)
    for (bug_id, setup), result in trials.items():
        if setup == "full_gate":
            (folder / f"{bug_id}.json").write_text(json.dumps({"events": result["events"]}) + "\n", "utf-8", newline="\n")
    return path


def main(bug_ids: list[str], model: Model | None, parts: set[str]) -> Path:
    judged = calibration(bug_ids) if "gate" in parts else {}
    trials = setups(bug_ids, model) if model and "setups" in parts else {}
    attacked = attacks.run_all(model) if model and "attacks" in parts else None
    notes = [f"{len(bug_ids)} bugs, one run per bug and setup. Small sample: read the counts, not just the rates.",
             "Gate calibration judges reference fixes and hand-written wrong fixes; no model takes part.",
             *split_notes(judged, lambda b: benchfiles.bug(b)["split"])]  # fmt: skip
    return write_report(report(bug_ids, model.name if model else "none", trials, judged, attacked, notes), trials)
