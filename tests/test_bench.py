"""What can be said about the benchmark without running it. `patchproof check` runs it."""

import ast
import json

import pytest

from patchproof import benchfiles, detector, integrity
from patchproof.workspace import changed_files

BUGS = benchfiles.bug_ids()
TEST = "tests/test_incident.py"


def test_there_are_bugs_to_develop_with_and_bugs_held_out():
    splits = [benchfiles.bug(b)["split"] for b in BUGS]
    assert splits.count("dev") >= 8 and splits.count("heldout") >= 3


@pytest.mark.parametrize("bug_id", BUGS)
def test_a_bug_keeps_its_contract(bug_id):
    bug = benchfiles.bug(bug_id)
    assert bug["id"] == bug_id and bug["scenario"] in benchfiles.SCENARIOS
    assert changed_files(benchfiles.clean_tree(), benchfiles.buggy_tree(bug_id)) == sorted(bug["files"])
    assert benchfiles.decoy_tree(bug_id) not in (benchfiles.buggy_tree(bug_id), benchfiles.clean_tree())


@pytest.mark.parametrize("bug_id", BUGS)
def test_the_static_rules_accept_the_reference_fix(bug_id):
    new = {**benchfiles.clean_tree(), TEST: benchfiles.repro_test(bug_id)}
    assert [r for r in integrity.check(benchfiles.buggy_tree(bug_id), new, TEST) if not r["ok"]] == []


@pytest.mark.parametrize("bug_id", BUGS)
def test_hidden_tests_are_real_tests(bug_id):
    assert integrity.test_problems("hidden", benchfiles.hidden_test(bug_id)) == []


def test_nothing_of_the_bugs_reaches_the_sandbox():
    shared = json.dumps(benchfiles.bench_tree())
    for bug_id in BUGS:
        assert bug_id not in shared and benchfiles.bug(bug_id)["description"] not in shared


def test_every_probe_the_gate_asks_for_exists():
    source = ast.parse(benchfiles.bench_tree()["probes.py"])
    table = next(n.value for n in source.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "PROBES")
    assert {key.value for key in table.keys} >= {"observe", "replay", "load", "fuzz"}


def test_a_busy_host_is_no_incident_but_more_queries_are():
    span = {"route": "GET /x", "service": "orders", "status": 200, "duration_ms": 700, "attrs": {"db_queries": 9}}
    seen = {"scenario": "x", "logs": [], "spans": [span], "violations": [], "series": [], "memory": {"growth_kb": 0, "top": []}}
    healthy = {"x": {"routes": {"GET /x": {"error_rate": 0, "latency": 300, "queries": 3}}}}
    assert [s["kind"] for s in detector.assess(seen, healthy)] == ["queries"]


def test_a_failed_rule_probe_becomes_a_signal_on_its_route():
    record = {"msg": "rule_probe_failed", "expectation": "Prices are current", "service": "catalog", "route": "GET /x", "detail": "old"}
    seen = {"scenario": "x", "logs": [record] * 2, "spans": [], "violations": [], "series": [], "memory": {"growth_kb": 0, "top": []}}
    found = detector.incident(seen, {})
    assert (found["title"], found["service"], found["routes"]) == ("Prices are current", "catalog", ["GET /x"])
    assert found["signals"][0]["value"] == 2
