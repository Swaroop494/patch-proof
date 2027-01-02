"""Append-only event log in SQLite. An incident's summary is a fold over its events."""

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from . import config


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def blank_summary(incident_id: str, recorded: bool = False) -> dict:
    return {
        "id": incident_id, "title": "Watching for a failure", "service": "", "severity": "low",
        "status": "running", "stage": "detect", "attempt": 0, "max_attempts": config.MAX_ATTEMPTS,
        "opened_at": now(), "closed_at": None, "recorded": recorded,
        "checks_passed": 0, "tokens": 0, "model_calls": 0, "duration_s": 0,
    }  # fmt: skip


def fold(summary: dict, event: dict) -> dict:
    """The summary after one more event. Pure, so a rebuilt log gives the same summary."""
    s, kind, data = dict(summary), event["type"], event["data"]
    if event["seq"] == 1:
        s["opened_at"] = event["ts"]
    if s["status"] == "running":
        s["stage"] = event["stage"]
        elapsed = datetime.fromisoformat(event["ts"]) - datetime.fromisoformat(s["opened_at"])
        s["duration_s"] = round(elapsed.total_seconds())
    match kind:
        case "incident.opened":
            s |= {key: data[key] for key in ("title", "service", "severity")}
        case "model.called":
            s["model_calls"] += 1
            s["tokens"] += data["prompt_tokens"] + data["completion_tokens"]
        case "patch.proposed":
            s |= {"attempt": data["attempt"], "checks_passed": 0}
        case "check.started" if data["check"] == "integrity":
            s["checks_passed"] = 0
        case "check.finished" if data["passed"]:
            s["checks_passed"] += 1
        case "pr.opened":
            s["status"] = "awaiting_approval"
        case "handover":
            s |= {"status": "handed_over", "closed_at": event["ts"]}
        case "failed":
            s |= {"status": "failed", "closed_at": event["ts"]}
        case "decision":
            s |= {"status": "approved" if data["decision"] == "approve" else "rejected", "closed_at": event["ts"]}
    return s


class Conflict(RuntimeError):
    pass


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS incidents (
                n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, bug_id TEXT, summary TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT NOT NULL, seq INTEGER NOT NULL,
                ts TEXT NOT NULL, stage TEXT NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL,
                UNIQUE (incident_id, seq));
        """)

    def create(self, bug_id: str | None = None, recorded: bool = False) -> str:
        with self._lock:
            n = self._db.execute("INSERT INTO incidents (bug_id, summary) VALUES (?, '{}')", (bug_id,)).lastrowid
            incident_id = f"INC-{n:04d}"
            self._db.execute(
                "UPDATE incidents SET id = ?, summary = ? WHERE n = ?",
                (incident_id, json.dumps(blank_summary(incident_id, recorded)), n),
            )
            return incident_id

    def append(
        self, incident_id: str, stage: str, type: str, data: dict, ts: str | None = None, expect: str | None = None
    ) -> dict:
        """Add an event. With `expect`, only if the incident still has that status, so two decisions cannot both win."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                summary = self.summary(incident_id)
                if expect and summary["status"] != expect:
                    raise Conflict(f"{incident_id} is {summary['status'].replace('_', ' ')}")
                seq = self._db.execute(
                    "SELECT coalesce(max(seq), 0) + 1 FROM events WHERE incident_id = ?", (incident_id,)
                ).fetchone()[0]
                event = {"incident_id": incident_id, "seq": seq, "ts": ts or now(), "stage": stage, "type": type}
                cursor = self._db.execute(
                    "INSERT INTO events (incident_id, seq, ts, stage, type, data) VALUES (?, ?, ?, ?, ?, ?)",
                    (*event.values(), json.dumps(data)),
                )
                event = {"id": cursor.lastrowid, **event, "data": data}
                self._db.execute(
                    "UPDATE incidents SET summary = ? WHERE id = ?", (json.dumps(fold(summary, event)), incident_id)
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            return event

    def summary(self, incident_id: str) -> dict:
        """Raises KeyError for an unknown incident."""
        with self._lock:
            row = self._db.execute("SELECT summary FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if row is None:
            raise KeyError(incident_id)
        return json.loads(row["summary"])

    def bug_of(self, incident_id: str) -> str:
        with self._lock:
            return self._db.execute("SELECT bug_id FROM incidents WHERE id = ?", (incident_id,)).fetchone()["bug_id"]

    def summaries(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT summary FROM incidents ORDER BY n DESC").fetchall()
        return [json.loads(row["summary"]) for row in rows]

    def events(self, incident_id: str | None = None, after: int = 0, limit: int = -1) -> list[dict]:
        where, args = ("AND incident_id = ?", [incident_id]) if incident_id else ("", [])
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM events WHERE id > ? {where} ORDER BY id LIMIT ?", (after, *args, limit)
            ).fetchall()
        return [{**dict(row), "data": json.loads(row["data"])} for row in rows]

    def last_event_id(self) -> int:
        with self._lock:
            return self._db.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]

    def fail_interrupted(self) -> None:
        """A run lives in a thread, so one that was running when the process died can never finish."""
        for summary in self.summaries():
            if summary["status"] == "running":
                self.append(summary["id"], summary["stage"], "failed", {"reason": "PatchProof stopped during this run"})

    def load_recorded(self, folder: Path) -> None:
        """Import the committed incidents into an empty store."""
        if self.summaries():
            return
        for path in sorted(folder.glob("*.json")):
            incident_id = self.create(recorded=True)
            for event in json.loads(path.read_text("utf-8"))["events"]:
                self.append(incident_id, event["stage"], event["type"], event["data"], event["ts"])
