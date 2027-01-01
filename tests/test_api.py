import pytest
from fastapi.testclient import TestClient

from patchproof import api, config
from patchproof.llm import ScriptedModel
from patchproof.store import Store
from patchproof.workspace import Workspace

TOKEN = {"X-Approver-Token": "secret"}
APPROVE = {"decision": "approve", "note": "", "by": "Sam"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "RESULTS", tmp_path / "results")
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
