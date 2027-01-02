import pytest

from patchproof import gate, runner
from patchproof.benchfiles import SCENARIOS
from patchproof.evaluate import split_notes
from patchproof.gate import Gate, changes, explained, follows, noticed_enough, slower


@pytest.mark.parametrize(("before", "after", "route", "fine"), [
    (200, 200, "GET /a", True),  # another body where the incident was seen
    (409, 200, "GET /a", True),
    (200, 404, "GET /a", False),  # an ordinary request is refused now
    (200, 500, "GET /a", False),
    (500, 503, "GET /a", False),
    (200, 200, "GET /b", False),  # nothing was wrong there
    (500, 200, "GET /b", True),  # nobody relied on a crash
    (500, 403, "GET /b", False),
])  # fmt: skip
def test_only_the_incident_excuses_a_changed_answer(before, after, route, fine):
    assert explained({"status": before, "route": route}, {"status": after, "route": route}, ["GET /a"]) is fine


def answer(body, status=200):
    return {"status": status, "body": body}


@pytest.mark.parametrize(("before", "after", "fine"), [
    ({"items": [{"id": 2, "tax": 79}]}, {"items": [{"id": 2, "tax": 71}]}, True),  # the history repeats the order
    ({"spent": 1100}, {"spent": 1092}, True),  # a sum moves as far as what it adds up
    ({"spent": 1100}, {"spent": 1000}, False),
    ({"items": [{"id": 2, "tax": 79}]}, {"items": []}, False),  # an order went missing
    ({"tax": 79, "note": "a"}, {"tax": 71, "note": "b"}, False),  # one known change does not excuse another
    ({"open": True}, {"open": False}, False),
])  # fmt: skip
def test_other_routes_may_show_what_the_fix_corrected(before, after, fine):
    known = changes({"tax": 79, "total": 943}, {"tax": 71, "total": 935})
    assert follows(answer(before), answer(after), known) is fine
    assert not follows(answer(before), answer(after, 404), known)


@pytest.mark.parametrize(("slow_ms", "ok"), [(20, True), (400, False)])
def test_traffic_the_old_code_cannot_finish_is_not_held_against_the_fix(monkeypatch, slow_ms, ok):
    def load(ms, *broken, failed=0):
        return {"samples": {name: [["GET /x", ms, 2]] * 30 for name in SCENARIOS if name not in broken},
                "failed": dict.fromkeys(SCENARIOS, 0) | {SCENARIOS[2]: failed}, "broken": dict.fromkeys(broken, "KeyError: 'id'")}  # fmt: skip

    watched = []
    old, new = load(20, SCENARIOS[0], failed=3), load(slow_ms)
    monkeypatch.setattr(gate, "run", lambda *_, **__: [old, new, new, {"error": "timed out after 120 s"} if ok else old])
    monkeypatch.setattr(Gate, "_observe", lambda _self, _tree, names: watched.extend(names) or ([], []))
    check = Gate({}, {"routes": [], "scenario": SCENARIOS[1]}, lambda *_: None)._performance({}, {}, {})
    assert check.passed is ok
    assert watched == (SCENARIOS if ok else SCENARIOS[:3])


@pytest.mark.parametrize(("count", "after", "slow"), [
    (4, {"p95_ms": 352, "median_ms": 27}, False),  # one scripted delay among four requests
    (4, {"p95_ms": 352, "median_ms": 90}, True),
    (40, {"p95_ms": 352, "median_ms": 27}, True),  # enough requests for the tail to count
])  # fmt: skip
def test_a_single_slow_request_is_no_slower_route(count, after, slow):
    assert slower({"p95_ms": 24, "median_ms": 23, "count": count}, {**after, "count": count}) is slow


@pytest.mark.parametrize(("killed", "mutants", "enough"), [
    (0, 0, True), (0, 1, False), (1, 2, True), (1, 3, False), (6, 10, True), (5, 10, False),
])  # fmt: skip
def test_tests_must_notice_most_breaks(killed, mutants, enough):
    assert noticed_enough(killed, mutants) is enough


def test_undoing_a_docstring_is_no_break():
    code = 'def f(a):\n    """{}"""\n    return a {} 1  # {}\n'
    assert runner._meaning(code.format("Old.", "+", "x")) == runner._meaning(code.format("New.", "+", "y"))
    assert runner._meaning(code.format("Old.", "+", "x")) != runner._meaning(code.format("Old.", "-", "x"))


def test_held_out_results_are_shown_on_their_own():
    judged = {("a", "correct"): {"passed": True}, ("a", "decoy"): {"passed": False},
              ("b", "correct"): {"passed": False}, ("b", "decoy"): {"passed": True}}  # fmt: skip
    notes = split_notes(judged, {"a": "dev", "b": "heldout"}.get)
    assert "1 of 1 correct fixes accepted, 1 of 1 wrong fixes caught" in notes[0]
    assert "0 of 1 correct fixes accepted, 0 of 1 wrong fixes caught" in notes[1]
