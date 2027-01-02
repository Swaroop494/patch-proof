"""HTTP API and event stream for the dashboard. Reading is open on localhost, every action needs the approver's token."""

import asyncio
import hmac
import json
import threading
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import benchfiles, config, live, sandbox
from .llm import Model
from .pipeline import go_live, run_incident
from .store import Conflict, Store
from .workspace import Workspace

DIST = config.ROOT / "dashboard" / "dist"
MAX_RUNNING = 2


class NewIncident(BaseModel):
    bug_id: str


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field("", max_length=2000)
    by: str = Field(min_length=1, max_length=80)


def create_app(store: Store, model: Model, token: str) -> FastAPI:
    stopped = threading.Event()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        store.fail_interrupted()
        store.load_recorded(config.RESULTS / "incidents")
        yield
        stopped.set()

    app = FastAPI(title="PatchProof", lifespan=lifespan)
    # Stops a web page from reaching this server through DNS rebinding.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    def approver(x_approver_token: Annotated[str, Header()] = "") -> None:
        if not hmac.compare_digest(x_approver_token.encode(), token.encode()):
            raise HTTPException(401, "This action needs the approver's token. Open the link that `patchproof serve` printed.")

    def known(incident_id: str) -> dict:
        try:
            return store.summary(incident_id)
        except KeyError:
            raise HTTPException(404, f"There is no incident {incident_id}") from None

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "model": model.name, "docker": sandbox.available(), "live": live.available()}

    @app.get("/api/incidents")
    def incidents() -> list[dict]:
        return store.summaries()

    @app.get("/api/incidents/{incident_id}")
    def incident(incident_id: str) -> dict:
        return {"incident": known(incident_id), "events": store.events(incident_id)}

    @app.get("/api/events")
    async def events(request: Request, after: Annotated[int | None, Query(ge=0)] = None,
                     last_event_id: Annotated[int | None, Header()] = None) -> StreamingResponse:  # fmt: skip
        """A reconnecting browser sends Last-Event-ID, which is newer than the `after` in its original address."""
        start = last_event_id if last_event_id is not None else after

        async def stream():
            last = store.last_event_id() if start is None else start
            quiet = 0.0
            yield "retry: 2000\n\n"
            while not stopped.is_set() and not await request.is_disconnected():
                batch = await asyncio.to_thread(store.events, None, last, 200)
                for event in batch:
                    last = event["id"]
                    yield f"id: {last}\ndata: {json.dumps(event)}\n\n"
                if batch:
                    quiet = 0.0
                    continue
                await asyncio.sleep(0.25)
                quiet += 0.25
                if quiet >= 15:
                    quiet = 0.0
                    yield ": still here\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @app.get("/api/bugs")
    def bugs() -> list[dict]:
        keys = ("id", "category", "split", "service", "symptom")
        return [{key: benchfiles.bug(bug_id)[key] for key in keys} for bug_id in benchfiles.bug_ids()]

    @app.post("/api/incidents", status_code=202, dependencies=[Depends(approver)])
    def open_incident(body: NewIncident) -> dict:
        try:
            benchfiles.bug(body.bug_id)
        except KeyError:
            raise HTTPException(404, f"There is no bug {body.bug_id}") from None
        if not sandbox.available():
            raise HTTPException(503, "Docker is not running or the sandbox image is missing. Run `patchproof setup`.")
        if sum(s["status"] == "running" for s in store.summaries()) >= MAX_RUNNING:
            raise HTTPException(429, f"{MAX_RUNNING} incidents are already running. Wait for one to finish.")
        incident_id = store.create(body.bug_id)
        args = (store, incident_id, body.bug_id, model, stopped)
        threading.Thread(target=run_incident, args=args, name=incident_id, daemon=True).start()
        return {"id": incident_id}

    @app.post("/api/incidents/{incident_id}/decision", dependencies=[Depends(approver)])
    def decide(incident_id: str, body: Decision) -> dict:
        if known(incident_id)["recorded"]:
            raise HTTPException(409, "This incident is a recording, so there is nothing left to decide")
        data = body.model_dump()
        try:
            store.append(incident_id, "review", "decision", data, expect="awaiting_approval")
        except Conflict as conflict:
            raise HTTPException(409, str(conflict)) from None
        if body.decision == "approve":
            # Only this request merges, and only with the human's token. The agent has no such tool.
            Workspace(config.DATA / "workspaces" / incident_id).merge(f"patchproof/{incident_id.lower()}", body.by)
            if live.available():
                threading.Thread(target=go_live, args=(store, incident_id), daemon=True).start()
        return store.summary(incident_id)

    @app.get("/api/benchmark")
    def benchmark() -> FileResponse:
        path = config.RESULTS / "benchmark.json"
        if not path.exists():
            raise HTTPException(404, "Nothing has been measured yet. Run `patchproof evaluate`.")
        return FileResponse(path, media_type="application/json")

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if not (DIST / "index.html").exists():
            raise HTTPException(503, "The dashboard is not built. Run `npm ci && npm run build` in dashboard/.")
        file = (DIST / path).resolve()
        if file.is_file() and file.is_relative_to(DIST.resolve()):
            return FileResponse(file)
        return FileResponse(DIST / "index.html")  # the app's own router takes it from here

    return app


