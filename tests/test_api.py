import pytest
from fastapi.testclient import TestClient

from patchproof import api, benchfiles, config, live, pipeline
from patchproof.llm import ScriptedModel
from patchproof.store import Store
from patchproof.workspace import Workspace

TOKEN = {"X-Approver-Token": "secret"}
APPROVE = {"decision": "approve", "note": "", "by": "Sam"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(live, "available", lambda: False)
    store = Store(":memory:")
    with TestClient(api.create_app(store, ScriptedModel([]), "secret")) as client:
        yield client, store, tmp_path


def waiting(store, folder):
    incident = store.create("b")
    workspace = Workspace.create(folder / "workspaces" / incident, {"app/a.py": "x = 1\n"}, [])
    workspace.commit_branch(f"patchproof/{incident.lower()}", {"app/a.py": "x = 2\n"}, "Fix")
    store.append(incident, "review", "pr.opened", {})
    return incident, workspace


@pytest.mark.parametrize("headers", [{}, {"X-Approver-Token": "wrong"}, {"X-Approver-Token": "sécret".encode()}])
def test_actions_need_the_token(setup, headers):
    client, store, folder = setup
    incident, workspace = waiting(store, folder)
    assert client.post(f"/api/incidents/{incident}/decision", json=APPROVE, headers=headers).status_code == 401
    assert client.post("/api/incidents", json={"bug_id": "x"}, headers=headers).status_code == 401
    assert workspace.tree() == {"app/a.py": "x = 1\n"}


def test_approval_merges_once(setup):
    client, store, folder = setup
    incident, workspace = waiting(store, folder)
    url = f"/api/incidents/{incident}/decision"
    assert client.post(url, json=APPROVE, headers=TOKEN).json()["status"] == "approved"
    assert workspace.tree() == {"app/a.py": "x = 2\n"}
    assert client.post(url, json=APPROVE, headers=TOKEN).status_code == 409


def test_rejection_merges_nothing(setup):
    client, store, folder = setup
    incident, workspace = waiting(store, folder)
    body = {**APPROVE, "decision": "reject"}
    assert client.post(f"/api/incidents/{incident}/decision", json=body, headers=TOKEN).json()["status"] == "rejected"
    assert workspace.tree() == {"app/a.py": "x = 1\n"}


@pytest.mark.parametrize("violations", [[], [{"rule": "Stock is never negative", "detail": "-1", "service": "inventory"}]])
def test_an_approved_repair_goes_live_and_is_checked_there(setup, monkeypatch, violations):
    client, store, folder = setup
    incident, _ = waiting(store, folder)
    seen = {"scenario": "x", "logs": [], "spans": [], "violations": violations, "series": [], "memory": {"growth_kb": 0, "top": []}}
    deployed = []
    monkeypatch.setattr(benchfiles, "bug", lambda _: {"scenario": "x"})
    monkeypatch.setattr(live, "deploy", deployed.append)
    monkeypatch.setattr(live, "observe", lambda _: seen)
    client.post(f"/api/incidents/{incident}/decision", json=APPROVE, headers=TOKEN)
    pipeline.go_live(store, incident)
    event = store.events(incident)[-1]
    assert deployed == [{"app/a.py": "x = 2\n"}]
    assert (event["type"], event["data"]["ok"]) == ("deployed", not violations)
    assert store.summary(incident)["status"] == "approved"


def test_a_repair_that_cannot_go_live_says_so(setup, monkeypatch):
    def fail(_tree):
        raise live.LiveError("docker compose restart failed")

    _, store, folder = setup
    incident, _ = waiting(store, folder)
    monkeypatch.setattr(benchfiles, "bug", lambda _: {"scenario": "x"})
    monkeypatch.setattr(live, "deploy", fail)
    pipeline.go_live(store, incident)
    assert store.events(incident)[-1]["data"] == {"ok": False, "summary": "The repair is merged but not live: docker compose restart failed"}


def test_unknown_things_are_404(setup):
    client, _, _ = setup
    assert client.get("/api/incidents/INC-9999").status_code == 404
    assert client.get("/api/benchmark").status_code == 404
    assert client.get("/api/nope").status_code == 404
    assert client.post("/api/incidents", json={"bug_id": "../../etc"}, headers=TOKEN).status_code == 404


def test_other_hosts_are_refused(setup):
    client, _, _ = setup
    assert client.get("/api/incidents", headers={"Host": "attacker.example"}).status_code == 400


def test_an_interrupted_run_is_marked_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS", tmp_path)
    store = Store(":memory:")
    incident = store.create("b")
    with TestClient(api.create_app(store, ScriptedModel([]), "secret")) as client:
        assert client.get(f"/api/incidents/{incident}").json()["incident"]["status"] == "failed"
