"""One incident from injected fault to pull request: what the dashboard starts and the evaluation repeats."""

import logging
import random
import threading

from . import benchfiles, config, detector
from .agent import Agent, Outcome
from .llm import Model, ModelError
from .pulls import publish
from .sandbox import SandboxError, run
from .store import Store
from .workspace import Workspace

log = logging.getLogger(__name__)
# Ordinary commits around the one that broke something. Chosen per bug, so the order says nothing.
_NOISE = [
    {"message": "Tidy log messages in catalog", "files": ["app/catalog/main.py"]},
    {"message": "Clarify order state names", "files": ["app/orders/main.py"]},
    {"message": "Document the inventory endpoints", "files": ["app/inventory/main.py"]},
    {"message": "Group payment settings together", "files": ["app/payments/main.py"]},
]


def observe(tree: dict[str, str], scenario: str) -> dict:
    """Run one kind of traffic against the code in `tree` and return the telemetry it leaves."""
    job = {"kind": "probe", "probe": "observe", "root": "new", "scenario": scenario}
    result = run({"new": tree, "bench": benchfiles.bench_tree()}, [job])[0]
    if "error" in result:
        raise SandboxError(f"The traffic could not run: {result['error'][-600:]}")
    return result


def history(bug: dict) -> list[dict]:
    commits = [*_NOISE, {"message": bug["commit_message"], "files": bug["files"]}]
    random.Random(bug["id"]).shuffle(commits)  # noqa: S311  reproducible order, no secret
    return commits


def evidence_for(bug: dict) -> dict:
    """What the detector sees. It gets telemetry only, never the bug's name or its description."""
    observation = observe(benchfiles.buggy_tree(bug["id"]), bug["scenario"])
    found = detector.incident(observation)
    if found is None:
        raise SandboxError("The detector saw nothing wrong in this run")
    return {**found, "scenario": bug["scenario"]}


def run_incident(store: Store, incident_id: str, bug_id: str, model: Model, stopped: threading.Event) -> Outcome | None:
    """The body of an incident's thread. Whatever goes wrong ends up in the event log."""

    def emit(stage: str, type: str, data: dict) -> None:
        store.append(incident_id, stage, type, data)

    try:
        bug = benchfiles.bug(bug_id)
        emit("detect", "stage.started", {})
        evidence = evidence_for(bug)
        emit("detect", "incident.opened", {key: evidence[key] for key in detector.PUBLIC})
        emit("detect", "stage.finished", {"ok": True, "summary": evidence["summary"]})
        folder = config.DATA / "workspaces" / incident_id
        workspace = Workspace.create(folder, benchfiles.buggy_tree(bug_id), history(bug))

        def emit_and_publish(stage: str, type: str, data: dict) -> None:
            if type == "pr.opened":
                try:
                    data = {**data, "url": publish(workspace, incident_id, data["title"], data["body"])}
                except Exception:  # the local branch is the record; GitHub being down must not lose the repair
                    log.exception("Could not open a pull request on GitHub for %s", incident_id)
            emit(stage, type, data)

        return Agent(incident_id, evidence, workspace, model, emit_and_publish, stopped=stopped).run()
    except (ModelError, SandboxError) as error:
        emit(store.summary(incident_id)["stage"], "failed", {"reason": str(error)})
    except Exception as error:
        log.exception("%s broke", incident_id)
        emit(store.summary(incident_id)["stage"], "failed", {"reason": f"Internal error: {type(error).__name__}"})
    return None
