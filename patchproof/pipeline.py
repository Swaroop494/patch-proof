"""One incident from injected fault to pull request: what the dashboard starts and the evaluation repeats."""

import logging
import random
import threading

from . import benchfiles, config, detector, live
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


def live_evidence(bug: dict) -> dict | None:
    """The same from running services, if the live shop is up. None if it shows nothing: memory, for one, it cannot show."""
    if not live.available():
        return None
    try:
        with live.lock:
            live.deploy(benchfiles.buggy_tree(bug["id"]))
            found = detector.incident(live.observe(bug["scenario"]))
    except live.LiveError:
        log.exception("The live shop failed, the sandbox takes over")
        return None
    return found and {**found, "scenario": bug["scenario"]}


def go_live(store: Store, incident_id: str) -> None:
    """Put an approved repair into the live shop, and send the traffic of the incident again. Only an approval calls this."""
    scenario = benchfiles.bug(store.bug_of(incident_id))["scenario"]
    try:
        with live.lock:
            live.deploy(Workspace(config.DATA / "workspaces" / incident_id).tree())
            found = detector.incident(live.observe(scenario))
        summary = f"The same traffic still shows a failure. {found['summary']}" if found else "The same traffic raises no alarm any more."
        store.append(incident_id, "review", "deployed", {"ok": found is None, "summary": summary})
    except Exception as error:
        log.exception("%s could not go live", incident_id)
        reason = str(error) if isinstance(error, live.LiveError) else type(error).__name__
        store.append(incident_id, "review", "deployed", {"ok": False, "summary": f"The repair is merged but not live: {reason}"})


def run_incident(store: Store, incident_id: str, bug_id: str, model: Model, stopped: threading.Event) -> Outcome | None:
    """The body of an incident's thread. Whatever goes wrong ends up in the event log."""

    def emit(stage: str, type: str, data: dict) -> None:
        store.append(incident_id, stage, type, data)

    try:
        bug = benchfiles.bug(bug_id)
        emit("detect", "stage.started", {})
        seen_live = live_evidence(bug)
        evidence = seen_live or evidence_for(bug)
        emit("detect", "incident.opened", {**{key: evidence[key] for key in detector.PUBLIC}, "live": seen_live is not None})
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
