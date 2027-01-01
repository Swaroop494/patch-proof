import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { CHECK_NAME, STAGE_NAME, STATUS_NAME, clock, day, duration } from "../format";
import { Decision } from "../incident/Decision";
import { CHECK_STATE, Checks, Diagnosis, Evidence, Ledger, Patches, Reproduction, Review, markState } from "../incident/stages";
import { useIncident, useReplay } from "../incident/useIncident";
import { Mark } from "../marks";
import { gsap, reducedMotion, useGSAP } from "../motion";
import type { CheckId, Stage } from "../types";
import { LoadError, Notice } from "../ui";
import { CHECKS, STAGES, reduce } from "../view";

/** Ticks once a second while the run is live, for the elapsed time. */
function useNow(on: boolean) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [on]);
  return now;
}

export function Component() {
  const id = useParams().id!;
  return <Incident key={id} id={id} />;
}

function Incident({ id }: { id: string }) {
  const { summary, log, link, error, retry } = useIncident(id);
  const replay = useReplay(log);
  const view = useMemo(() => reduce(replay.shown === null ? log : log.slice(0, Math.max(1, replay.shown))), [log, replay.shown]);
  const [picked, setPicked] = useState<Stage | null>(null);
  const [attemptPicked, setAttempt] = useState<number | null>(null);
  const [focus, setFocus] = useState<CheckId>();
  const panel = useRef<HTMLDivElement>(null);

  const stage = picked ?? view.stage;
  const replaying = replay.shown !== null;
  const live = view.status === "running" && !replaying;
  const now = useNow(live);

  useEffect(() => { document.title = `${id} · PatchProof`; }, [id]);
  useGSAP(() => {
    if (!reducedMotion() && panel.current) gsap.from(panel.current, { opacity: 0, y: 10, duration: 0.35, clearProps: "all" });
  }, [stage]);

  if (error?.status === 404) return (
    <main id="main" className="page"><Notice title={`${id} does not exist`}><p>Check the number, or pick the incident from the list.</p><Link className="button" to="/incidents" viewTransition>Open the incidents</Link></Notice></main>
  );
  if (error && !log.length) return <main id="main" className="page"><LoadError error={error} retry={retry} /></main>;
  if (!summary) return <main id="main" className="page"><IncidentSkeleton id={id} /></main>;

  const current = view.attempts.at(-1);
  const attempt = attemptPicked ?? current?.n ?? 1;
  const elapsed = (live ? now : Date.parse(view.lastAt ?? summary.opened_at)) - Date.parse(view.openedAt ?? summary.opened_at);
  const choose = (s: Stage) => { setPicked(s); setFocus(undefined); };

  return (
    <main id="main" className="page incident">
      <header className="incident-head">
        <div>
          <p className="crumb"><Link to="/incidents" viewTransition>Incidents</Link> <span aria-hidden="true">/</span> {id}</p>
          <h1>{view.opened?.title ?? summary.title}</h1>
        </div>
        <dl>
          <div><dt>Status</dt><dd className={`status is-${view.status}`}>{STATUS_NAME[view.status]}</dd></div>
          <div><dt>Severity</dt><dd className={`severity is-${summary.severity}`}>{summary.severity}</dd></div>
          <div><dt>Service</dt><dd>{summary.service}</dd></div>
          <div><dt>Attempt</dt><dd>{current?.n ?? 1} of {summary.max_attempts}</dd></div>
          <div><dt>{live ? "Running for" : "Took"}</dt><dd>{duration(Math.max(0, elapsed))}</dd></div>
        </dl>
      </header>

      <section className={`gate${replaying ? " is-replay" : ""}`} aria-label="The seven checks and the approval">
        {replaying && <p className="replay-flag">Replay of recorded events</p>}
        {!replaying && link === "lost" && <p className="replay-flag is-lost" role="status">Connection lost. Trying again; nothing is missed.</p>}
        <ol className="gate-marks">
          {CHECKS.map((c) => {
            const v = current?.checks[c];
            return (
              <li key={c}>
                <button type="button" className={`is-${v?.state ?? "waiting"}`} aria-pressed={stage === "verify" && focus === c}
                  onClick={() => { setPicked("verify"); setAttempt(null); setFocus(c); }}>
                  <Mark id={c} state={markState(v)} size={22} />
                  <b>{CHECK_NAME[c]}</b><span>{v ? CHECK_STATE[v.state] : "Waiting"}{v?.result && v.state !== "skipped" ? `, ${duration(v.result.duration_ms)}` : ""}</span>
                </button>
              </li>
            );
          })}
          <li>
            <button type="button" className={`is-${view.decision ? (view.decision.decision === "approve" ? "passed" : "failed") : view.status === "awaiting_approval" ? "yours" : "waiting"}`} onClick={() => choose("review")}>
              <Mark id="approver" size={22} state={view.decision ? (view.decision.decision === "approve" ? "passed" : "failed") : view.status === "awaiting_approval" ? "running" : "blank"} />
              <b>Approval</b><span>{view.decision ? (view.decision.decision === "approve" ? "Approved" : "Rejected") : view.status === "awaiting_approval" ? "Your turn" : "Waiting"}</span>
            </button>
          </li>
        </ol>
      </section>

      {view.stopped && (
        <section className={`stopped is-${view.stopped.kind}`}>
          <h2>{view.stopped.kind === "failed" ? "The run itself broke" : "Handed to a human"}</h2>
          <p>{view.stopped.reason}</p>
          <p className="aside">{view.stopped.kind === "failed" ? "This says nothing about the patch: nothing was proven and nothing was rejected." : "No attempt passed all seven checks, so nothing was proposed for merging."}</p>
        </section>
      )}
      {!replaying && view.status === "awaiting_approval" && <Decision id={id} onDecided={retry} />}
      {!replaying && view.status === "approved" && (
        <section className="entered">
          <div className="swap" aria-hidden="true"><i /><span><b className="old">{summary.service}</b><b className="new">{summary.service}, patched</b></span><i /></div>
          <p><strong>The fix is merged.</strong> Approved by {view.decision?.by || "an unnamed approver"}{view.lastAt && ` at ${clock(view.lastAt)}`}.</p>
          <Link className="button" to="/incidents" state={{ entered: id }} viewTransition>Back to the incidents</Link></section>
      )}
      {!["running", "awaiting_approval"].includes(summary.status) || view.decision || view.stopped || replaying ? (
        <section className="replay" aria-label="Replay">
          <button type="button" className="button" onClick={replay.playing ? replay.pause : replay.play}>{replay.playing ? "Pause" : replaying ? "Play" : "Replay this run"}</button>
          <input type="range" aria-label="Position in the replay" min={0} max={replay.total} step={50} value={replay.time ?? replay.total}
            aria-valuetext={`Event ${replay.shown ?? log.length} of ${log.length}`}
            style={{ "--at": `${(100 * (replay.time ?? replay.total)) / (replay.total || 1)}%` } as React.CSSProperties}
            onChange={(e) => replay.seek(+e.target.value)} />
          <p>{replaying ? <>Event {replay.shown} of {log.length}{view.lastAt && `, recorded ${clock(view.lastAt)}`}</> : `${log.length} events, recorded ${day(summary.opened_at)}`}<br />Long waits are shortened.</p>
          {replaying && <button type="button" className="quiet" onClick={() => { replay.close(); setPicked(null); }}>End replay</button>}
        </section>
      ) : null}

      <div className="work">
        <nav className="stages" aria-label="Stages">
          <ol>
            {STAGES.map((s) => {
              const v = view.stages[s];
              return (
                <li key={s}>
                  <button type="button" className={`is-${v.state}`} aria-current={s === stage ? "step" : undefined} onClick={() => choose(s)}>
                    <i aria-hidden="true" /><b>{STAGE_NAME[s]}</b>
                    <span>{v.summary || { waiting: "Waiting", running: "Working…", done: "Done", failed: "Stopped" }[v.state]}</span>
                    {v.started && v.finished && <time>{duration(Date.parse(v.finished) - Date.parse(v.started))}</time>}
                  </button>
                </li>
              );
            })}
          </ol>
          {picked && picked !== view.stage && live && <button type="button" className="quiet" onClick={() => setPicked(null)}>Follow the run</button>}
        </nav>
        <section className="panel" aria-label={STAGE_NAME[stage]}>
          <div ref={panel}>
            <h2>{{ detect: "Evidence", diagnose: "Diagnosis", reproduce: "Reproducing test", patch: "Patch", verify: "The seven checks", review: "Pull request" }[stage]}</h2>
            {stage === "detect" && <Evidence view={view} />}
            {stage === "diagnose" && <Diagnosis view={view} />}
            {stage === "reproduce" && <Reproduction view={view} />}
            {stage === "patch" && <Patches view={view} attempt={attempt} onAttempt={setAttempt} />}
            {stage === "verify" && <Checks view={view} attempt={attempt} onAttempt={setAttempt} focus={focus} />}
            {stage === "review" && <Review view={view} />}
          </div>
        </section>
        <Ledger entries={view.ledger} tokens={view.tokens} calls={view.modelCalls} />
      </div>
    </main>
  );
}

const IncidentSkeleton = ({ id }: { id: string }) => (
  <div className="incident" aria-busy="true">
    <header className="incident-head"><div><p className="crumb">Incidents / {id}</p><h1>Collecting the evidence…</h1></div></header>
    <div className="gate"><div className="skeleton" /></div>
    <div className="work"><div className="skeleton" /><div className="skeleton tall" /><div className="skeleton" /></div>
  </div>
);
