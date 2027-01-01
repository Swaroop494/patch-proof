"""The repair pipeline for one incident, as a plain state machine: diagnose, reproduce, patch, verify, hand to a human."""

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from . import config, prompts
from .gate import Gate, Verdict
from .integrity import test_problems
from .llm import Model, ModelError, parse_json, untrusted
from .sandbox import SandboxError, Tree, run
from .tools import Tools
from .workspace import PatchError, Workspace, apply_edits, changed_files, diff, parse_edits

SETUPS = {
    "tests_only": "Model with existing tests",
    "repro_test": "Agent with a reproducing test",
    "full_gate": "Agent with the full gate",
}
DIAGNOSE_STEPS = 12


class HandOver(Exception):
    """The agent is out of ideas or budget; a human takes the incident."""


@dataclass
class Outcome:
    accepted: bool = False
    patched: Tree | None = None
    test: str | None = None
    suspects: list[dict] = field(default_factory=list)
    attempts: int = 0
    failed_checks: list[str] = field(default_factory=list)
    reason: str = ""


def describe(evidence: dict) -> str:
    """The evidence as the model first sees it: the alarms, then the telling parts of logs and traces."""
    parts = ["Alarms:"]
    parts += [f"- {s['label']}: {s['value']} {s['unit']} (limit {s['limit']})" for s in evidence["signals"]]
    parts += ["", "Affected routes: " + (", ".join(evidence["routes"]) or "unknown")]
    seen, notable = set(), []
    for record in evidence["logs"]:
        key = (record.get("service"), record.get("msg"), record.get("route"), record.get("exc_type"))
        if record.get("level") in {"WARNING", "ERROR", "CRITICAL"} and key not in seen:
            seen.add(key)
            notable.append(json.dumps(record)[:1500])
    parts += ["", "Distinct warnings and errors:", *(notable[:15] or ["none"])]
    servers = [s for s in evidence["spans"] if s.get("route")]
    slowest = sorted(servers, key=lambda s: -s["duration_ms"])[:5]
    busiest = sorted(servers, key=lambda s: -s["attrs"].get("db_queries", 0))[:3]
    parts += ["", "Slowest requests and those with the most queries:"]
    parts += [json.dumps({k: s[k] for k in ("trace_id", "service", "route", "status", "duration_ms", "attrs")})[:600]
              for s in slowest + busiest]  # fmt: skip
    if evidence.get("issue"):
        parts += ["", "Issue filed by a user:", evidence["issue"]]
    return "\n".join(parts)


class Agent:
    """`emit(stage, type, data)` records what happens. `setup` picks how much proof a patch needs."""

    def __init__(
        self,
        incident_id: str,
        evidence: dict,
        workspace: Workspace,
        model: Model,
        emit: Callable[[str, str, dict], object],
        setup: str = "full_gate",
        salt: str = "",
        stopped: threading.Event | None = None,
    ) -> None:
        self.id, self.evidence, self.workspace, self.model = incident_id, evidence, workspace, model
        self.emit, self.setup, self.salt = emit, setup, salt
        self.stopped = stopped or threading.Event()
        self.tree = workspace.tree()
        self.tools = Tools(self.tree, workspace, evidence)
        self.test_path = f"tests/test_{incident_id.lower().replace('-', '_')}.py"
        self.outcome = Outcome()
        self._calls = self._tokens = 0

    def run(self) -> Outcome:
        """Never raises for anything the model or a patch does. ModelError and SandboxError mean the run itself broke."""
        try:
            self._stage("diagnose", self._diagnose)
            if self.setup != "tests_only":
                self._stage("reproduce", self._reproduce)
            self._repair()
        except HandOver as stop:
            self.outcome.reason = str(stop)
            self.emit("review", "handover", {"reason": str(stop)})
        return self.outcome

    def _stage(self, stage: str, work: Callable[[], str]) -> None:
        self.emit(stage, "stage.started", {})
        try:
            summary = work()
        except HandOver as stop:
            self.emit(stage, "stage.finished", {"ok": False, "summary": str(stop)})
            raise
        self.emit(stage, "stage.finished", {"ok": True, "summary": summary})

    def _ask(self, stage: str, purpose: str, messages: list[dict]) -> str:
        if self.stopped.is_set():
            raise HandOver("The run was stopped")
        if self._calls >= config.MAX_CALLS or self._tokens >= config.MAX_TOKENS:
            raise HandOver(f"The budget is used up: {self._calls} model calls, {self._tokens} tokens")
        reply = self.model.chat([{"role": "system", "content": prompts.SYSTEM}, *messages], self.salt)
        self._calls += 1
        self._tokens += reply.prompt_tokens + reply.completion_tokens
        self.emit(stage, "model.called", {
            "purpose": purpose, "model": self.model.name, "prompt_tokens": reply.prompt_tokens,
            "completion_tokens": reply.completion_tokens, "duration_ms": reply.duration_ms, "cached": reply.cached,
        })  # fmt: skip
        return reply.text

    # Diagnose

    def _diagnose(self) -> str:
        task = prompts.DIAGNOSE.replace("STEPS", str(DIAGNOSE_STEPS))
        messages = [{"role": "user", "content": f"{task}\n\n{untrusted('incident', describe(self.evidence))}"}]
        for step in range(DIAGNOSE_STEPS + 3):
            reply = self._ask("diagnose", "Find the cause", messages)
            messages.append({"role": "assistant", "content": reply})
            try:
                action = parse_json(reply)
                tool, args = str(action["tool"]), action.get("args") or {}
                if not isinstance(args, dict):
                    raise ValueError("args must be an object")
                if tool == "submit_diagnosis":
                    return self._submit(args)
            except (KeyError, ValueError, TypeError) as error:
                messages.append({"role": "user", "content": f"Invalid reply: {error}. Send one JSON object with tool and args."})
                continue
            result = self.tools.call(tool, args)
            self.emit("diagnose", "tool.called", {"tool": tool, "args": args, "summary": result.split("\n")[0][:200]})
            left = DIAGNOSE_STEPS - step - 1
            hint = f"{left} steps left." if left > 0 else "No steps left: submit_diagnosis now."
            messages.append({"role": "user", "content": f"{untrusted(tool, result)}\n{hint}"})
        raise HandOver("No diagnosis within the step limit")

    def _submit(self, args: dict) -> str:
        suspects = []
        for item in args["suspects"][:3]:
            path = str(item["file"]).removeprefix("shop/")
            if path not in self.tree:
                raise ValueError(f"{path} does not exist")
            lines = self.tree[path].splitlines()
            start = min(max(1, int(item["line_start"])), len(lines))
            end = min(max(start, int(item["line_end"])), len(lines))
            suspects.append({
                "file": path, "line_start": start, "line_end": end, "reason": str(item["reason"]),
                "confidence": min(1.0, max(0.0, float(item["confidence"]))),
                "code": "\n".join(lines[start - 1 : min(end, start + 39)]),
            })  # fmt: skip
        if not suspects:
            raise ValueError("Name at least one suspect")
        self.cause = str(args["cause"])
        self.outcome.suspects = suspects
        self.emit("diagnose", "diagnosis", {"cause": self.cause, "suspects": suspects})
        return f"{suspects[0]['file']}, lines {suspects[0]['line_start']} to {suspects[0]['line_end']}"

    def _context(self) -> str:
        """The diagnosis and every file that the fix could need, suspects first."""
        paths = [s["file"] for s in self.outcome.suspects] + self.tools.files_read
        sources, size = [], 0
        for path in dict.fromkeys(p for p in paths if p.startswith("app/") and p != "app/testing.py"):
            size += len(self.tree[path])
            if sources and size > 60_000:
                break
            sources.append(untrusted(path, self.tree[path]))
        where = "\n".join(f"- {s['file']}:{s['line_start']}-{s['line_end']}: {s['reason']}" for s in self.outcome.suspects)
        return "\n\n".join([
            untrusted("incident", describe(self.evidence)),
            untrusted("diagnosis", f"{self.cause}\n{where}"),
            *sources,
        ])  # fmt: skip

    # Reproduce

    def _test_guide(self) -> str:
        examples = [p for p in self.tree if p.startswith("tests/test_")]
        services = {s["file"].split("/")[1] for s in self.outcome.suspects}
        best = next((p for p in examples if any(name in p for name in services)), examples[0])
        return "\n\n".join(untrusted(path, self.tree[path]) for path in ("app/testing.py", "tests/conftest.py", best))

    @staticmethod
    def _python_block(reply: str) -> str:
        blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", reply.replace("\r\n", "\n"), re.S)
        if not blocks:
            raise ValueError("No ```python block found")
        return max(blocks, key=len)

    def _reproduce(self) -> str:
        task = f"{prompts.REPRODUCE}\n\n{self._context()}\n\nHow tests are written here:\n\n{self._test_guide()}"
        messages = [{"role": "user", "content": task}]
        for _ in range(config.REPRO_TRIES):
            reply = self._ask("reproduce", "Write the failing test", messages)
            try:
                code = self._python_block(reply)
                problem = self._try_test(code)
            except ValueError as error:
                problem = str(error)
            if not problem:
                return f"Fails {config.REPRO_RUNS} times out of {config.REPRO_RUNS} on the current code"
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"That file does not reproduce the incident.\n{untrusted('test output', problem)}\n"
                 "Correct it and send the complete file again."},
            ]  # fmt: skip
        raise HandOver(f"No reliable failing test after {config.REPRO_TRIES} tries")

    def _try_test(self, code: str) -> str:
        """Run a candidate against the broken code. Returns what is wrong with it, or nothing if it is good."""
        try:
            if problems := test_problems(self.test_path, code):
                return "; ".join(problems)
        except SyntaxError as error:
            return f"Syntax error in line {error.lineno}: {error.msg}"
        job = {"kind": "pytest", "root": "old", "targets": [self.test_path], "repeat": config.REPRO_RUNS, "timeout": 60}
        runs = run({"old": {**self.tree, self.test_path: code}}, [job])[0]["runs"]
        failures = [[t for t in r["tests"] if t["outcome"] == "failure" and "AssertionError" in t["message"] + t["text"]]
                    for r in runs]  # fmt: skip
        broken = next((r for r in runs if r["exit"] not in (0, 1) or any(t["outcome"] == "error" for t in r["tests"])), None)
        # The same test has to fail each time, or a later pass would prove nothing.
        steady = set.intersection(*({t["id"] for t in failed} for failed in failures))
        reliable = broken is None and bool(steady)
        shown = next((t["text"] or t["message"] for failed in failures for t in failed if t["id"] in steady), "")
        detail = shown or next((t["text"] for r in runs for t in r["tests"] if t["outcome"] != "passed"), runs[0]["output"])
        self.emit("reproduce", "reproduction", {
            "test_path": self.test_path, "test_code": code, "failure": detail[-3000:], "reliable": reliable,
            "runs": [{"passed": r["exit"] == 0, "duration_ms": r["duration_ms"]} for r in runs],
        })  # fmt: skip
        if reliable:
            self.outcome.test = code
            return ""
        if broken:
            return f"The test breaks instead of failing an assertion:\n{detail[-2500:] or broken['output']}"
        if all(r["exit"] == 0 for r in runs):
            return "All tests pass on the current, broken code, so they do not show the defect."
        return f"No single test fails with an AssertionError every time.\n{detail[-2500:]}"

    # Patch and verify

    def _repair(self) -> None:
        gate = Gate(self.tree, self.evidence, self.emit, self.setup)
        base = f"{prompts.PATCH}\n\n{self._context()}"
        feedback: list[str] = []
        for attempt in range(1, config.MAX_ATTEMPTS + 1):
            self.outcome.attempts = attempt
            self._stage("patch", lambda n=attempt: self._patch(base, feedback, n))
            verdict = self._verify(gate, attempt)
            if not verdict.passed and verdict.failed == ["mutation"] and attempt < config.MAX_ATTEMPTS:
                # The patch held up; the tests did not. Better tests, then the same patch again.
                if self._strengthen(verdict):
                    verdict = self._verify(gate, attempt)
            self.outcome.failed_checks = verdict.failed
            if verdict.passed:
                self.outcome.accepted = True
                self._open_pr()
                return
            patch = diff(self.tree, self.outcome.patched)
            feedback.append(f"Attempt {attempt} was rejected.\n{untrusted('rejected patch', patch)}\n"
                            f"{untrusted('reason', verdict.explain())}")  # fmt: skip
        raise HandOver(f"No patch passed in {config.MAX_ATTEMPTS} attempts. Last failure: {', '.join(verdict.failed)}")

    def _patch(self, base: str, feedback: list[str], attempt: int) -> str:
        test = f"\n\nThe reproducing test:\n{untrusted(self.test_path, self.outcome.test)}" if self.outcome.test else ""
        history = "\n\nStart again from the current code; earlier attempts are not applied.\n" + "\n\n".join(feedback)
        messages = [{"role": "user", "content": base + test + (history if feedback else "")}]
        for _ in range(3):
            reply = self._ask("patch", f"Write patch {attempt}", messages)
            try:
                patched = apply_edits(self.tree, parse_edits(reply))
            except PatchError as error:
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": f"The patch could not be applied. {untrusted('error', str(error))}\n"
                              "Send the whole reply again, corrected."}]  # fmt: skip
                continue
            self.outcome.patched = patched
            rationale = re.search(r"RATIONALE:\s*(.*?)\s*(?=^FILE:)", reply, re.S | re.M)
            self.rationale = rationale[1] if rationale else ""
            text = diff(self.tree, patched)
            lines = [line for line in text.splitlines() if not line.startswith(("+++", "---"))]
            self.emit("patch", "patch.proposed", {
                "attempt": attempt, "diff": text, "files": changed_files(self.tree, patched),
                "additions": sum(line.startswith("+") for line in lines),
                "deletions": sum(line.startswith("-") for line in lines), "rationale": self.rationale,
            })  # fmt: skip
            return f"Attempt {attempt}: {', '.join(changed_files(self.tree, patched))}"
        raise HandOver("The model gave no patch that applies")

    def _verify(self, gate: Gate, attempt: int) -> Verdict:
        self.emit("verify", "stage.started", {})
        test = {self.test_path: self.outcome.test} if self.outcome.test else {}
        verdict = gate.judge(self.outcome.patched, test, attempt)
        summary = "Every check passed" if verdict.passed else f"Rejected by {', '.join(verdict.failed)}"
        self.emit("verify", "stage.finished", {"ok": verdict.passed, "summary": summary})
        return verdict

    def _strengthen(self, verdict: Verdict) -> bool:
        """Ask for tests that notice the surviving mutants. They must still fail on the broken code."""
        parts = [prompts.STRENGTHEN, untrusted(self.test_path, self.outcome.test),
                 untrusted("patch", diff(self.tree, self.outcome.patched)), untrusted("surviving changes", verdict.explain()),
                 self._test_guide()]  # fmt: skip
        reply = self._ask("reproduce", "Strengthen the test", [{"role": "user", "content": "\n\n".join(parts)}])
        try:
            return not self._try_test(self._python_block(reply))
        except ValueError:
            return False

    def _open_pr(self) -> None:
        files = {path: self.outcome.patched[path] for path in changed_files(self.tree, self.outcome.patched)}
        if self.outcome.test:
            files[self.test_path] = self.outcome.test
        branch = f"patchproof/{self.id.lower()}"
        title = f"Fix {self.evidence['title'][0].lower()}{self.evidence['title'][1:]}"
        body = "\n\n".join([
            f"## Cause\n{self.cause}", f"## Change\n{self.rationale}",
            f"## Proof\nAttempt {self.outcome.attempts} passed every check of the `{self.setup}` setup.",
            "Written by PatchProof. Only a human can merge it.",
        ])  # fmt: skip
        commit = self.workspace.commit_branch(branch, files, f"{title}\n\n{self.rationale}")
        self.emit("review", "pr.opened",
                  {"branch": branch, "base": "main", "commit": commit, "title": title, "body": body, "url": None})  # fmt: skip


__all__ = ["SETUPS", "Agent", "HandOver", "ModelError", "Outcome", "SandboxError"]
