import { useState } from "react";
import { SeriesChart, Signals, Trace } from "../charts";
import { CHECK_NAME, clock, count, duration, num } from "../format";
import { Mark, type MarkState } from "../marks";
import type { CheckId, LogRecord } from "../types";
import { Choice, Code, Diff } from "../ui";
import { CHECKS, type Attempt, type CheckView, type LedgerEntry, type View } from "../view";

const Pending = ({ children }: { children: string }) => <p className="pending">{children}</p>;

const isError = (l: LogRecord) => /error|critical|fatal/i.test(l.level);

function Logs({ logs }: { logs: LogRecord[] }) {
  const [text, setText] = useState("");
  const [level, setLevel] = useState<"all" | "errors">("all");
  const needle = text.trim().toLowerCase();
  const shown = logs.filter((l) => (level === "all" || isError(l)) && (!needle || JSON.stringify(l).toLowerCase().includes(needle)));
  return (
    <section>
      <div className="section-head">
        <h3>Logs</h3>
        <div className="tools">
          <input type="search" placeholder="Filter logs" aria-label="Filter logs" value={text} onChange={(e) => setText(e.target.value)} />
          <Choice label="Log level" value={level} onChange={setLevel}
            options={[{ value: "all", label: `All ${logs.length}` }, { value: "errors", label: `Errors ${logs.filter(isError).length}` }]} />
        </div>
      </div>
      <ol className="logs" tabIndex={0} aria-label="Log lines">
        {shown.map((l, i) => (
          <li key={i} className={isError(l) ? "is-bad" : ""}>
            <time>{clock(l.ts)}</time><b>{l.level}</b><span>{l.service}</span>
            <div>{l.msg}{l.exc_type && <> <strong>{l.exc_type}: {l.exc}</strong></>}
              {l.stack && <details><summary>Stack</summary><pre>{l.stack}</pre></details>}</div>
          </li>
        ))}
        {!shown.length && <li className="none">No log line matches.</li>}
      </ol>
    </section>
  );
}

export function Evidence({ view }: { view: View }) {
  const o = view.opened;
  if (!o) return <Pending>Waiting for the detector to attach its evidence.</Pending>;
  return (
    <>
      <p className="lead">{o.summary}</p>
      <section><h3>Signals against their limits</h3><Signals signals={o.signals} /></section>
      {o.series.length > 0 && <section className="charts">{o.series.map((s) => <SeriesChart key={s.name} series={s} />)}</section>}
      {o.spans.length > 0 && (
        <section><h3>Trace</h3><p className="aside">Bars show how long each span took. Spans do not record when they started.</p><Trace spans={o.spans} /></section>
      )}
      <Logs logs={o.logs} />
    </>
  );
}

export function Diagnosis({ view }: { view: View }) {
  const d = view.diagnosis;
  if (!d) return <Pending>The diagnoser is reading traces, logs and recent commits. Its suspects appear here.</Pending>;
  return (
    <>
      <p className="lead">{d.cause}</p>
      <ol className="suspects">
        {d.suspects.map((s, i) => (
          <li key={i}>
            <div className="suspect-head">
              <span className="rank">{i + 1}</span>
              <div><p className="path">{s.file}:{s.line_start}{s.line_end > s.line_start && `–${s.line_end}`}</p><p>{s.reason}</p></div>
              <p className="confidence"><strong>{Math.round(s.confidence * 100)}%</strong> confidence
                <i aria-hidden="true"><b style={{ width: `${s.confidence * 100}%` }} /></i></p>
            </div>
            {s.code && <Code source={s.code} start={s.line_start} label={`Code of ${s.file}`} />}
          </li>
        ))}
      </ol>
    </>
  );
}

export function Reproduction({ view }: { view: View }) {
  const all = view.reproductions;
  const [chosen, setChosen] = useState<number | null>(null);
  const r = all[chosen ?? all.length - 1] ?? all.at(-1);
  if (!r) return <Pending>The reproducer is writing a test that fails on the broken code.</Pending>;
  const failed = r.runs.filter((x) => !x.passed).length;
  return (
    <>
      <p className="lead">{r.reliable
        ? `The test fails on the broken code every time: ${failed} of ${r.runs.length} runs.`
        : `Not reliable yet: the test failed in ${failed} of ${r.runs.length} runs on the broken code.`}</p>
      {all.length > 1 && (
        <div className="row"><p>The first test let a deliberate break through, so the agent wrote a stronger one.</p>
          <Choice label="Version of the test" value={chosen ?? all.length - 1} onChange={setChosen}
            options={all.map((_, i) => ({ value: i, label: i ? `Stronger test${all.length > 2 ? ` ${i}` : ""}` : "First test" }))} /></div>
      )}
      <ul className="runs" aria-label="Runs on the broken code">
        {r.runs.map((run, i) => (
          <li key={i} className={run.passed ? "is-odd" : ""}><b>Run {i + 1}</b> {run.passed ? "passed" : "failed"} <span>{duration(run.duration_ms)}</span></li>
        ))}
      </ul>
      {r.failure && <section><h3>How it fails</h3><pre className="code plain" tabIndex={0}>{r.failure}</pre></section>}
      <section><p className="path">{r.test_path}</p><Code source={r.test_code} label="The reproducing test" /></section>
    </>
  );
}

export function AttemptPicker({ attempts, value, onChange }: { attempts: Attempt[]; value: number; onChange: (n: number) => void }) {
  if (attempts.length < 2) return null;
  return <Choice label="Attempt" value={value} onChange={onChange}
    options={attempts.map((a) => ({ value: a.n, label: `Attempt ${a.n}${a.verdict ? (a.verdict.passed ? ", proven" : ", refused") : ""}` }))} />;
}

export function Patches({ view, attempt, onAttempt }: { view: View; attempt: number; onAttempt: (n: number) => void }) {
  const [compare, setCompare] = useState(false);
  const made = view.attempts.filter((a) => a.patch);
  if (!made.length) return <Pending>The patcher is working in its sandbox. The diff appears here.</Pending>;
  const current = made.find((a) => a.n === attempt) ?? made.at(-1)!;
  const shown = compare ? made : [current];
  return (
    <>
      {made.length > 1 && (
        <div className="row">
          {!compare && <AttemptPicker attempts={made} value={current.n} onChange={onAttempt} />}
          <button type="button" className="quiet" aria-pressed={compare} onClick={() => setCompare(!compare)}>{compare ? "Show one attempt" : "Compare attempts"}</button>
        </div>
      )}
      <div className={compare ? "compare" : ""}>
        {shown.map(({ n, patch, verdict }) => (
          <article key={n}>
            {compare && <h3>Attempt {n}{verdict && !verdict.passed && <span className="bad"> refused by {verdict.failed.map((c) => CHECK_NAME[c].toLowerCase()).join(", ")}</span>}</h3>}
            <p className="lead">{patch!.rationale}</p>
            <p className="aside">{count(patch!.additions)} added, {count(patch!.deletions)} removed in {patch!.files.length} {patch!.files.length === 1 ? "file" : "files"}</p>
            <Diff diff={patch!.diff} label={`Patch ${n}`} />
          </article>
        ))}
      </div>
    </>
  );
}

const MARK_STATE: Record<CheckView["state"], MarkState> = { running: "running", passed: "passed", failed: "failed", skipped: "skipped" };
export const markState = (c?: CheckView): MarkState => (c ? MARK_STATE[c.state] : "blank");
export const CHECK_STATE = { running: "Checking", passed: "Passed", failed: "Failed", skipped: "Not run" };
const TRIES: Record<CheckId, string> = {
  integrity: "Looks for deleted or weakened tests and disabled error handling.",
  reproduction: "The new test must fail before the patch and pass after it, several times in a row.",
  existing_tests: "Runs the whole existing suite.",
  replay: "Sends recorded requests to old and new code and compares the answers.",
  business_rules: "Stock never below zero, no order charged twice.",
  performance: "Latency and memory must stay within set limits.",
  mutation: "Breaks the changed lines on purpose. The tests must notice.",
};

export function Checks({ view, attempt, onAttempt, focus }: { view: View; attempt: number; onAttempt: (n: number) => void; focus?: CheckId }) {
  const current = view.attempts.find((a) => a.n === attempt) ?? view.attempts.at(-1);
  if (!current) return <Pending>No patch has reached the gate yet.</Pending>;
  const weight = (c: CheckId) => (c === focus ? -1 : { failed: 0, running: 1, passed: 2, skipped: 4 }[current.checks[c]?.state as "failed"] ?? 3);
  const sorted = [...CHECKS].sort((a, b) => weight(a) - weight(b));
  return (
    <>
      <AttemptPicker attempts={view.attempts} value={current.n} onChange={onAttempt} />
      {current.round > 1 && <p className="aside">Second proof: only mutation failed the first time, so the same patch went through the whole gate again with a stronger test.</p>}
      <ol className="checks">
        {sorted.map((id) => {
          const c = current.checks[id];
          const r = c?.result;
          return (
            <li key={id} id={`check-${id}`} className={`check is-${c?.state ?? "waiting"}${id === focus ? " is-focus" : ""}`}>
              <Mark id={id} state={markState(c)} size={44} />
              <div>
                <h3>{CHECK_NAME[id]} <span className="check-state">{c ? CHECK_STATE[c.state] : "Waiting"}{r && c.state !== "skipped" && `, ${duration(r.duration_ms)}`}</span></h3>
                <p>{r?.summary || TRIES[id]}</p>
                {r && r.metrics.length > 0 && (
                  <dl className="metrics">{r.metrics.map((m, i) => <div key={i}><dt>{m.label}</dt><dd>{typeof m.value === "number" ? num(m.value) : m.value} {m.unit}</dd></div>)}</dl>
                )}
                {r && r.details.length > 0 && (
                  <details open={c.state === "failed" || id === focus}>
                    <summary>{r.details.filter((d) => !d.ok).length ? `${r.details.filter((d) => !d.ok).length} of ${r.details.length} did not hold` : `All ${r.details.length} held`}</summary>
                    <ul>{[...r.details].sort((a, b) => +a.ok - +b.ok).map((d, i) => (
                      <li key={i} className={d.ok ? "" : "is-bad"}><b>{d.ok ? "Held" : "Broke"}</b><span>{d.label}</span>{d.note && <em>{d.note}</em>}</li>
                    ))}</ul>
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </>
  );
}

export function Review({ view }: { view: View }) {
  const { pr, decision, deployed } = view;
  if (!pr) return <Pending>{view.stopped ? "No pull request was opened." : "A pull request opens once a patch has passed all seven checks."}</Pending>;
  return (
    <>
      {decision && (
        <p className="lead">{decision.decision === "approve" ? "Approved" : "Rejected"} by {decision.by || "an unnamed approver"}{decision.note && <>: “{decision.note}”</>}</p>
      )}
      {deployed && <p className={deployed.ok ? "" : "error"} role="status"><b>{deployed.ok ? "Live." : "Not fixed live."}</b> {deployed.summary}</p>}
      <article className="pr">
        <h3>{pr.title}</h3>
        <dl className="metrics">
          <div><dt>Branch</dt><dd><code>{pr.branch}</code></dd></div><div><dt>Into</dt><dd><code>{pr.base}</code></dd></div>
          <div><dt>Commit</dt><dd><code>{pr.commit.slice(0, 10)}</code></dd></div>
          <div><dt>Where</dt><dd>{pr.url && /^https?:\/\//.test(pr.url) ? <a href={pr.url} target="_blank" rel="noreferrer">Open the pull request</a> : "Local branch, not pushed"}</dd></div>
        </dl>
        <pre className="pr-body">{pr.body}</pre>
      </article>
    </>
  );
}

export function Ledger({ entries, tokens, calls }: { entries: LedgerEntry[]; tokens: number; calls: number }) {
  const [only, setOnly] = useState<"all" | "model" | "tool">("all");
  const shown = entries.filter((e) => only === "all" || e.kind === only).reverse();
  return (
    <aside className="ledger" aria-label="Ledger of tool and model calls">
      <h2>Ledger</h2>
      <p className="ledger-sum"><strong>{count(calls)}</strong> model calls, <strong>{count(tokens)}</strong> tokens</p>
      <Choice label="Show" value={only} onChange={setOnly} options={[{ value: "all", label: "All" }, { value: "model", label: "Model" }, { value: "tool", label: "Tools" }]} />
      <ol tabIndex={0} aria-label="Calls, newest first">
        {shown.map((e) => (
          <li key={e.id} className={`is-${e.kind}`}>
            <time>{clock(e.ts)}</time>
            {e.kind === "model" ? (
              <div><b>{e.data.purpose}</b><p>{count(e.data.prompt_tokens)} in, {count(e.data.completion_tokens)} out, {e.data.cached ? "from cache" : duration(e.data.duration_ms)}</p><p className="model-name">{e.data.model}</p></div>
            ) : (
              <details><summary><code>{e.data.tool}</code> {e.data.summary}</summary><pre>{JSON.stringify(e.data.args, null, 2)}</pre></details>
            )}
          </li>
        ))}
        {!shown.length && <li className="none">Nothing called yet.</li>}
      </ol>
    </aside>
  );
}
