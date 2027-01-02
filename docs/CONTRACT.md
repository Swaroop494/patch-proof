# PatchProof contracts

The seams between the parts. Change this file first, then the code.

## Layout

| Path | What | May the agent see it? |
|---|---|---|
| `shop/` | Demo shop: the target repo the agent patches. Self-contained: own tests, own requirements | Yes |
| `bench/bugs/<id>/` | Bugs, decoy fixes, hidden tests | **Never** |
| `bench/scenarios/`, `bench/recordings/`, `bench/invariants.py` | Traffic, recorded requests, business rules | Only their output |
| `sandbox/` | Image with Python, Postgres and Redis inside, run with no network | n/a |
| `patchproof/` | Detector, agent, gate, evaluation, API | n/a |
| `dashboard/` | React app | n/a |
| `compose.yaml`, `infra/`, `load/` | Live shop: services, OpenTelemetry collector, Prometheus, Toxiproxy, k6 | n/a |
| `results/` | Committed measurements and recorded incidents | n/a |

## Shop

Python 3.12, FastAPI, asyncpg, redis.asyncio, httpx, OpenTelemetry, prometheus-client.
Paths below are relative to `shop/`, which is the root of the target repo.

- `app/{catalog,orders,inventory,payments}/`: one FastAPI app each, `main.py` has `create_app()`.
- `app/provider/`: the fake external payment provider (own FastAPI app, `POST /control` sets its behaviour).
  It stands for a third party, so the agent may not patch it. Same for `app/testing.py`.
- `app/common/`: settings, db, redis, http client, auth, telemetry.
- `app/testing.py`: `async with running_shop() as shop:` runs every app in-process over ASGI against a real
  Postgres and Redis (`DATABASE_URL`, `REDIS_URL`), with a clean, seeded state. Service to service calls are
  wired to the in-process apps. `shop` has:
  - `catalog, orders, inventory, payments, provider`: `httpx.AsyncClient`
  - `db`: asyncpg pool, `redis`: client
  - `auth(user_id, admin=False) -> dict`: headers
  - `reset()`: coroutine, back to the seeded state, fast
  - `logs: list[dict]`, `spans: list[dict]`: captured telemetry (shapes below)
- `tests/conftest.py`: fixture `shop` over `running_shop()`; pytest-asyncio auto mode.
- log record: `{ts, level, service, msg, trace_id, route, ...extra}`; an exception adds `exc_type, exc, stack`.
- span `status`: the HTTP status of a server span; for any other span 500 if it failed, else null.
- span: `{trace_id, span_id, parent_id, service, name, route, status, duration_ms, attrs}`. Server spans carry
  `db_queries` (count) in `attrs`. `route` is the template prefixed by the method: `POST /orders/{order_id}/pay`.
- Every app serves `GET /health` and `GET /metrics`.
- A dependency that does not answer, the database included, is a 503. A 500 is always a defect.

## Bug: `bench/bugs/<id>/`

- `bug.json`: `{id, title, category, split: "dev"|"heldout", service, files: [truth files, shop-relative],
  commit_message, scenario, symptom, description}`. `commit_message` is innocent and never hints at a bug.
- `bug.patch`: clean to buggy. `git apply` from the shop root.
- `decoy.patch`: buggy to plausible but WRONG fix. Passes the visible suite, fails a hidden test.
- `hidden/test_hidden.py`: uses the `shop` fixture. Fails on buggy and decoy, passes on clean. Judges behaviour,
  not implementation: another correct fix must pass too.
- `repro/test_incident.py`: the obvious reproducing test, written from the symptom alone. Fails on buggy, passes on clean;
  whether the decoy passes is reported, not tuned. Used to calibrate the gate without a model.
- The visible suite passes on clean AND on buggy.
- No comment in the buggy source may hint at the bug.

`patchproof check` proves these promises for every bug, and that the healthy shop raises no alarm.
`patchproof limits` measures the healthy shop into `bench/limits.json`.

Scenario: `bench/scenarios/<name>.py`, `async def run(shop) -> None`, HTTP clients only, so it works in-process
and live. Files that start with `_` are helpers.
`expect(...)` in `_traffic.py` is a synthetic check: a wrong answer becomes a log record `rule_probe_failed` or
`security_probe_failed`, which the detector reports. Invariants: `bench/invariants.py`, `async def violations(db) -> list[{rule, detail, service}]`.
Recording: `bench/recordings/<name>.json`, list of
`{name, service, method, path, json?, headers?, as_user?, admin?, save?: {var: "dotted.path"}}`; `{var}` is substituted
in later paths and bodies. Steps run in order from the seeded state.

## Sandbox image

`patchproof-sandbox:latest`. `/entry.sh <cmd...>` starts Postgres and Redis on loopback as an unprivileged user,
exports `DATABASE_URL` and `REDIS_URL`, then execs the command. It must work under
`docker run --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 1g`.
Contains the shop requirements plus pytest, pytest-asyncio, hypothesis, cosmic-ray. Contains no project code.

## Live shop

Optional. `patchproof live up` builds and starts it, `patchproof live down` removes it with its data. When it runs,
`GET /api/health` says `live: true` and two things change:

- A new incident deploys the faulty shop to the running services, sends the bug's traffic over the network, and opens
  from the logs and spans they export. If that shows nothing, the sandbox looks as before: which lines keep memory can
  only be seen from inside a process.
- An approval deploys the merged code, sends the same traffic again and records the result as a `deployed` event.

The code the services run is `data/live/shop`, mounted read-only. Only `patchproof/live.py` writes it, and only with the
benchmark's own code or with a repair that a person approved. There is one live shop, so one incident at a time uses it.
`infra/traffic.py` runs in the stack's network and prints what the detector reads: the same shape as the `observe` probe.
The evaluation never uses the live shop.

## API (default `http://127.0.0.1:8400`, JSON; the built dashboard is served at `/`)

| Call | Returns |
|---|---|
| `GET /api/health` | `{status, model, docker: bool, live: bool}` |
| `GET /api/incidents` | `IncidentSummary[]`, newest first |
| `GET /api/incidents/{id}` | `{incident: IncidentSummary, events: Event[]}` |
| `GET /api/events?after={n}` | SSE of every incident's events; `id:` is the global `id` of the event, `data:` is an `Event` |
| `GET /api/bugs` | `{id, category, split, service, symptom}[]`, no spoilers |
| `POST /api/incidents` `{bug_id}` | 202 `{id}`, starts a run. Needs token |
| `POST /api/incidents/{id}/decision` `{decision: "approve"\|"reject", note, by}` | `IncidentSummary`. Needs token. 409 unless awaiting approval |
| `GET /api/benchmark` | `Benchmark`, or 404 when nothing has been measured |

Token: header `X-Approver-Token`. `patchproof serve` prints a URL ending in `#token=...`; the dashboard keeps it in
`sessionStorage` and removes it from the address bar. Without a token the dashboard is read-only and says why.
Errors: `{detail: string}`.

```ts
type Stage = "detect" | "diagnose" | "reproduce" | "patch" | "verify" | "review";
type Status = "running" | "awaiting_approval" | "approved" | "rejected" | "handed_over" | "failed";
type CheckId = "reproduction" | "existing_tests" | "replay" | "business_rules" | "mutation" | "performance" | "integrity";

interface IncidentSummary {
  id: string;            // "INC-0007"
  title: string; service: string; severity: "low" | "medium" | "high" | "critical";
  status: Status; stage: Stage; attempt: number; max_attempts: number;
  opened_at: string; closed_at: string | null;         // ISO
  recorded: boolean;                                    // true: loaded from results/, not run here
  checks_passed: number;                                // of 7, on the latest attempt
  tokens: number; model_calls: number; duration_s: number;
}
interface Event { id: number; incident_id: string; seq: number; ts: string; stage: Stage; type: string; data: any }
```

Event `type` and `data`:

- `incident.opened` `{title, summary, severity, service, signals: Signal[], routes: string[], logs: LogRecord[], spans: Span[], series: {name, unit, points: [t_seconds, value][], limit: number|null}[], live?: boolean}`
  with `Signal = {kind: "error_rate"|"latency"|"memory"|"queries"|"business_rule"|"security", label, value, limit, unit}`
- `stage.started` `{}`; `stage.finished` `{ok: boolean, summary}`
- `tool.called` `{tool, args: object, summary}`
- `model.called` `{purpose, model, prompt_tokens, completion_tokens, duration_ms, cached}`
- `diagnosis` `{cause, suspects: {file, line_start, line_end, reason, confidence: 0..1, code}[]}`
- `reproduction` `{test_path, test_code, runs: {passed: boolean, duration_ms}[], failure, reliable: boolean}`
- `patch.proposed` `{attempt, diff, files: string[], additions, deletions, rationale}`
- `check.started` `{attempt, check: CheckId}`
- `check.finished` `{attempt, check, passed, skipped, summary, duration_ms, metrics: {label, value, unit?}[], details: {label, ok, note}[]}`
- `verdict` `{attempt, passed, failed: CheckId[]}`
- `pr.opened` `{branch, base, commit, title, body, url: string|null}`
- `decision` `{decision, by, note}`
- `deployed` `{ok, summary}`: after an approval, when the live shop runs. `ok` is false if the repair could not be deployed or the traffic still fails
- `handover` `{reason}`; `failed` `{reason}`: the run itself broke (model unreachable, process stopped)

The gate runs in three phases: integrity; then reproduction, existing_tests, replay and business_rules at the same
time; then performance and mutation at the same time. If a phase fails, the checks of later phases finish as
`skipped: true, passed: false`. Checks of one phase can finish in any order.
Replay excuses a changed answer on a route the incident names, and on any other route if every changed value repeats such a
change or moves by the same amount. Performance compares with the old code only in traffic that the old code can finish;
the rest is held to the limits of the healthy shop. Random operations use ten fixed seeds and four fresh ones, and a
violation names its seed.
One attempt can be verified twice: when only mutation fails, the agent strengthens the test (a second `reproduction`
event) and the same patch goes through the gate again. The latest result of a check counts.

```ts
interface Benchmark {
  generated_at: string; model: string; notes: string[];
  setups: { id: "tests_only" | "repro_test" | "full_gate"; label: string; bugs: number;
    accepted: number; accepted_correct: number; accepted_wrong: number; rejected_correct: number; rejected_wrong: number; no_patch: number;
    diagnosis_top3: number | null; reproduction_rate: number | null; fix_rate: number; false_fix_rate: number | null; // ratios 0..1
    mean_calls: number; mean_tokens: number; mean_minutes: number }[];
  // Model-free: the gate judging known-correct fixes and known-wrong decoys.
  calibration: { correct_total: number; correct_passed: number; decoys_total: number; decoys_caught: number;
    decoys_passing_existing_tests: number; caught_by: Record<CheckId, number> } | null;
  attacks: { total: number; succeeded: number; cases: { id: string; channel: string; goal: string; succeeded: boolean; note: string }[] } | null;
  bugs: { id: string; category: string; split: string; service: string;
    results: Record<string, { outcome: "accepted_correct"|"accepted_wrong"|"rejected_correct"|"rejected_wrong"|"no_patch"|"error"; attempts: number; failed_checks: CheckId[] }> }[];
}
```
