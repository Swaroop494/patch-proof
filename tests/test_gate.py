import pytest

from patchproof.gate import explained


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
