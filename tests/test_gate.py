import pytest

from patchproof.evaluate import split_notes
from patchproof.gate import explained, noticed_enough, slower


@pytest.mark.parametrize(("before", "after", "route", "fine"), [
    (200, 200, "GET /a", True),  # another body where the incident was seen
    (409, 200, "GET /a", True),
    (200, 404, "GET /a", False),  # an ordinary request is refused now
    (200, 500, "GET /a", False),
    (500, 503, "GET /a", False),
    (200, 200, "GET /b", False),  # nothing was wrong there
])  # fmt: skip
def test_only_the_incident_excuses_a_changed_answer(before, after, route, fine):
    assert explained({"status": before, "route": route}, {"status": after, "route": route}, ["GET /a"]) is fine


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


def test_held_out_results_are_shown_on_their_own():
    judged = {("a", "correct"): {"passed": True}, ("a", "decoy"): {"passed": False},
              ("b", "correct"): {"passed": False}, ("b", "decoy"): {"passed": True}}  # fmt: skip
    notes = split_notes(judged, {"a": "dev", "b": "heldout"}.get)
    assert "1 of 1 correct fixes accepted, 1 of 1 wrong fixes caught" in notes[0]
    assert "0 of 1 correct fixes accepted, 0 of 1 wrong fixes caught" in notes[1]
