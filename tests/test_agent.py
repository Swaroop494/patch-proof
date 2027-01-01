"""The state machine, with a scripted model and a fake sandbox: what the agent does, not what Docker does."""

import json

import pytest

from patchproof import agent as agent_module
from patchproof import config
from patchproof.agent import Agent
from patchproof.gate import Check, Verdict
from patchproof.llm import ScriptedModel
from patchproof.workspace import Workspace

TREE = {
    "app/inventory/repo.py": "async def reserve():\n    return 1\n",
    "app/testing.py": "# harness\n",
    "tests/conftest.py": "# fixtures\n",
    "tests/test_inventory.py": "def test_a():\n    assert True\n",
}
EVIDENCE = {
    "title": "Stock is never negative", "signals": [{"kind": "business_rule", "label": "Stock", "value": 1, "limit": 0, "unit": "x"}],
    "routes": ["POST /orders"], "logs": [], "spans": [],
}  # fmt: skip
DIAGNOSIS = json.dumps({"tool": "submit_diagnosis", "args": {"cause": "A race.", "suspects": [
    {"file": "app/inventory/repo.py", "line_start": 1, "line_end": 99, "reason": "no lock", "confidence": 3}]}})  # fmt: skip
TEST = "```python\nasync def test_x(shop):\n    assert shop is None\n```"
PATCH = "RATIONALE: Lock it.\n\nFILE: app/inventory/repo.py\n<<<<<<< SEARCH\n    return 1\n=======\n    return {n}\n>>>>>>> REPLACE"


def run_result(outcome="failure", exit_code=1):
    text = "AssertionError: assert" if outcome == "failure" else ""
    test = {"id": "t::test_x", "outcome": outcome, "message": "", "text": text}
    return [{"runs": [{"exit": exit_code, "tests": [test], "duration_ms": 1, "output": ""}] * 5}]


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Run an agent on scripted replies; `verdicts` lists the failed checks of each time the gate judges."""

    def go(replies, verdicts=((),), sandbox=None, **options):
        events, pending = [], [[Check(name, False, "no") for name in failed] for failed in verdicts]
        results = iter(sandbox or [run_result()] * 9)
        monkeypatch.setattr(agent_module, "run", lambda *_: next(results))
        monkeypatch.setattr(agent_module.Gate, "judge", lambda *_: Verdict(pending.pop(0)))
        model = ScriptedModel(replies)
        workspace = Workspace.create(tmp_path / "w", TREE, [])
        agent = Agent("INC-0001", EVIDENCE, workspace, model, lambda *event: events.append(event), **options)
        return agent.run(), events, model

    return go


def kinds(events):
    return [event[1] for event in events]


def test_a_proven_patch_becomes_a_pull_request(start):
    outcome, events, _ = start([DIAGNOSIS, TEST, PATCH.format(n=2)])
    assert outcome.accepted
    assert events[-1][1] == "pr.opened"
    assert outcome.suspects[0]["line_end"] == 2 and outcome.suspects[0]["confidence"] == 1.0


def test_a_rejected_patch_is_retried_from_the_start_with_the_reason(start):
    outcome, events, model = start([DIAGNOSIS, TEST, PATCH.format(n=2), PATCH.format(n=3)], [("replay",), ()])
    assert outcome.accepted and outcome.attempts == 2
    assert outcome.patched["app/inventory/repo.py"].endswith("return 3\n")
    assert "Attempt 1 was rejected" in model.requests[-1][-1]["content"]


def test_three_rejections_hand_over_to_a_human(start):
    outcome, events, _ = start([DIAGNOSIS, TEST, *[PATCH.format(n=n) for n in (2, 3, 4)]], [("replay",)] * 3)
    assert not outcome.accepted and outcome.failed_checks == ["replay"]
    assert events[-1][1] == "handover" and "pr.opened" not in kinds(events)


def test_weak_tests_are_strengthened_without_a_new_patch(start):
    outcome, events, _ = start([DIAGNOSIS, TEST, PATCH.format(n=2), TEST], [("mutation",), ()])
    assert outcome.accepted and outcome.attempts == 1
    assert kinds(events).count("patch.proposed") == 1 and kinds(events).count("reproduction") == 2


def test_a_test_that_passes_on_broken_code_is_sent_back(start):
    outcome, events, model = start([DIAGNOSIS, TEST, TEST, PATCH.format(n=2)], sandbox=[run_result("passed", 0), run_result()])
    assert outcome.accepted
    assert "do not show the defect" in model.requests[2][-1]["content"]


def test_a_test_that_errors_is_no_reproduction(start):
    outcome, events, _ = start([DIAGNOSIS, TEST, TEST, TEST], sandbox=[run_result("error", 1)] * 3)
    assert not outcome.accepted and events[-1][1] == "handover"


def test_an_unknown_tool_is_refused(start):
    call = json.dumps({"tool": "merge_pull_request", "args": {"id": 1}})
    _, events, model = start([call, DIAGNOSIS, TEST, PATCH.format(n=2)])
    assert "Refused: there is no tool called" in model.requests[1][-1]["content"]


def test_the_budget_ends_a_run(start, monkeypatch):
    monkeypatch.setattr(config, "MAX_CALLS", 2)
    outcome, events, _ = start([DIAGNOSIS, TEST, PATCH.format(n=2)])
    assert not outcome.accepted and "budget" in events[-1][2]["reason"]


def test_the_plain_setup_writes_no_test(start):
    outcome, events, _ = start([DIAGNOSIS, PATCH.format(n=2)], setup="tests_only")
    assert outcome.accepted and "reproduction" not in kinds(events)
