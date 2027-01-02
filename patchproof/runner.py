"""Runs inside the sandbox. Standard library here; the shop's own packages are only imported in child processes.

Reads jobs.json, runs every job against its source tree and prints one JSON line behind a nonce.
Code under test runs in children, whose output is captured, so it cannot reach this process's stdout by printing.
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

WORK = Path(__file__).resolve().parent


def _env(root: Path) -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": f"{root}:{WORK / 'bench'}", "PYTHONDONTWRITEBYTECODE": "1"}


def _pytest(root: Path, targets: list[str], timeout: float, fail_fast: bool = False) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".xml") as report:
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report.name}"]
        started = time.monotonic()
        try:
            done = subprocess.run(
                [*command, *(["-x"] if fail_fast else []), *targets],
                cwd=root, env=_env(root), capture_output=True, text=True, timeout=timeout,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return {"exit": None, "tests": [], "duration_ms": round(timeout * 1000), "output": "timed out"}
        duration = round((time.monotonic() - started) * 1000)
        tests = []
        try:
            cases = list(ET.parse(report.name).iter("testcase"))
        except ET.ParseError:
            cases = []
        for case in cases:
            bad = {child.tag: child for child in case}
            outcome = next((tag for tag in ("error", "failure", "skipped") if tag in bad), "passed")
            node = bad.get(outcome)
            tests.append({
                "id": f"{case.get('classname')}::{case.get('name')}",
                "outcome": outcome,
                "message": ((node.get("message") or "")[:600] if node is not None else ""),
                "text": ((node.text or "")[-3000:] if node is not None else ""),
            })  # fmt: skip
        return {"exit": done.returncode, "tests": tests, "duration_ms": duration, "output": done.stdout[-4000:]}


def pytest_job(job: dict) -> dict:
    root = WORK / job["root"]
    return {"runs": [_pytest(root, job["targets"], job.get("timeout", 120)) for _ in range(job.get("repeat", 1))]}


def child_job(job: dict) -> dict:
    """Run one of the functions in probes.py against the tree, in its own process."""
    root = WORK / job["root"]
    with tempfile.TemporaryDirectory() as folder:
        request, answer = Path(folder, "request.json"), Path(folder, "answer.json")
        request.write_text(json.dumps(job))
        try:
            done = subprocess.run(
                [sys.executable, str(WORK / "bench" / "probes.py"), str(request), str(answer)],
                cwd=root, env=_env(root), capture_output=True, text=True, timeout=job.get("timeout", 120),
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return {"error": f"timed out after {job.get('timeout', 120)} s"}
        if not answer.exists():
            return {"error": (done.stderr or done.stdout)[-3000:] or f"exit {done.returncode}"}
        return json.loads(answer.read_text())


# One meaningful replacement per comparison: its boundary or its opposite. Others are mostly equivalent or absurd.
_COMPARISONS = {"Lt_LtE", "LtE_Lt", "Gt_GtE", "GtE_Gt", "Eq_NotEq", "NotEq_Eq", "Is_IsNot", "IsNot_Is", "In_NotIn",
                "NotIn_In"}  # fmt: skip
_ARITHMETIC = {"Add_Sub", "Sub_Add", "Mul_Div", "Div_Mul", "FloorDiv_Mul", "Mod_Mul"}
_OTHERS = {"AddNot", "ReplaceTrueWithFalse", "ReplaceFalseWithTrue", "ReplaceAndWithOr", "ReplaceOrWithAnd",
           "ReplaceBreakWithContinue", "ReplaceContinueWithBreak", "ExceptionReplacer",
           "ZeroIterationForLoop"}  # fmt: skip


def _wanted(operator: str) -> bool:
    name = operator.removeprefix("core/")
    for prefix, allowed in (("ReplaceComparisonOperator_", _COMPARISONS), ("ReplaceBinaryOperator_", _ARITHMETIC)):
        if name.startswith(prefix):
            return name.removeprefix(prefix) in allowed
    return name in _OTHERS


def _mutants(path: str, source: str, lines: set[int]) -> list[dict]:
    """Cosmic Ray mutants that start on one of the given lines."""
    from cosmic_ray.ast import Visitor, get_ast
    from cosmic_ray.mutating import mutate_code
    from cosmic_ray.plugins import get_operator, operator_names

    class Finder(Visitor):
        def __init__(self, operator) -> None:
            self.operator, self.positions = operator, []

        def visit(self, node):
            self.positions += [start for start, _ in self.operator.mutation_positions(node)]
            return node

    found = []
    for name in sorted(filter(_wanted, operator_names())):
        operator = get_operator(name)()
        finder = Finder(operator)
        finder.walk(get_ast(source))
        for occurrence, (line, _) in enumerate(finder.positions):
            if line in lines and (mutated := mutate_code(source, operator, occurrence)):
                found.append({"path": path, "line": line, "label": name.removeprefix("core/"), "source": mutated})
    return found


def _spread(mutants: list[dict], limit: int) -> list[dict]:
    """At most `limit`, taking turns over the lines so that one busy line cannot use up the budget."""
    by_line: dict[tuple, list[dict]] = {}
    for mutant in mutants:
        by_line.setdefault((mutant["path"], mutant["line"]), []).append(mutant)
    queues, chosen = list(by_line.values()), []
    while queues and len(chosen) < limit:
        chosen += [queue.pop(0) for queue in queues]
        queues = [queue for queue in queues if queue]
    return chosen[:limit]


def _meaning(source: str) -> str:
    """The code without comments, layout and docstrings: two sources with the same meaning behave the same."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and ast.get_docstring(node) is not None:
            node.body = node.body[1:]
    return ast.dump(tree)


def mutation_job(job: dict) -> dict:
    """Break the changed lines on purpose and see whether the tests notice, or else the random operations."""
    root = WORK / job["root"]
    mutants = [
        {"path": r["path"], "line": r["line"], "label": "UndoHunk", "source": r["source"]} for r in job["reverts"]
    ]
    budget = max(0, job["limit"] - len(mutants))
    generated = []
    for path, lines in job["lines"].items():
        if path.endswith(".py"):
            generated += _mutants(path, (root / path).read_text(), set(lines))
    results = []
    for mutant in mutants + _spread(generated, budget):
        file = root / mutant["path"]
        original = file.read_text()
        try:
            if file.suffix == ".py" and _meaning(mutant["source"]) == _meaning(original):
                continue
            file.write_text(mutant["source"])
            run = _pytest(root, job["targets"], job.get("timeout", 60), fail_fast=True)
            by = "tests" if run["exit"] != 0 else ""
            if not by:
                seen = child_job({"kind": "probe", "probe": "fuzz", "root": job["root"], "seeds": job["seeds"]})
                by = "traffic" if seen.get("error") or seen["violations"] else ""
        except SyntaxError:
            continue
        finally:
            file.write_text(original)
        code = mutant["source"].splitlines()
        shown = code[mutant["line"] - 1].strip() if mutant["line"] <= len(code) else ""
        results.append({"path": mutant["path"], "line": mutant["line"], "label": mutant["label"], "code": shown[:160],
                        "killed": bool(by), "by": by})  # fmt: skip
    return {"mutants": results, "generated": len(generated) + len(mutants)}


JOBS = {"pytest": pytest_job, "probe": child_job, "mutation": mutation_job}


def main() -> None:
    plan = WORK / "jobs.json"
    request = json.loads(plan.read_text())
    plan.unlink()  # before any untrusted code runs, so the nonce stays secret
    results = [JOBS[job["kind"]](job) for job in request["jobs"]]
    sys.stdout.write(f"\n@@{request['nonce']}:{json.dumps(results)}")


if __name__ == "__main__":
    main()
