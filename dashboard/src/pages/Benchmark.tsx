import { useEffect, useState } from "react";
import { api, useLoad } from "../api";
import { CHECK_NAME, compact, day, num, share } from "../format";
import { Mark } from "../marks";
import type { Benchmark, Outcome, SetupId } from "../types";
import { Choice, LoadError, Notice } from "../ui";
import { CHECKS } from "../view";
import { AcceptedChart } from "./accepted";

const OUTCOME: Record<Outcome, string> = {
  accepted_correct: "Correct, accepted", accepted_wrong: "Wrong, accepted", rejected_correct: "Correct, refused",
  rejected_wrong: "Wrong, refused", no_patch: "No patch", error: "Run broke",
};
const ratio = (v: number | null, of: number) => (v === null ? "not measured" : share(Math.round(v * of), of));

function Calibration({ c }: { c: NonNullable<Benchmark["calibration"]> }) {
  const most = Math.max(1, ...CHECKS.map((k) => c.caught_by[k] ?? 0));
  return (
    <div className="calibration">
      <dl className="figures">
        <div><dt>Known-wrong fixes caught</dt><dd>{c.decoys_caught}<small> of {c.decoys_total}</small></dd></div>
        <div><dt>Of those, would pass the existing tests</dt><dd>{c.decoys_passing_existing_tests}<small> of {c.decoys_total}</small></dd></div>
        <div><dt>Correct fixes wrongly refused</dt><dd>{c.correct_total - c.correct_passed}<small> of {c.correct_total}</small></dd></div>
      </dl>
      <div>
        <h3>Which check caught them</h3>
        <ul className="caught">
          {CHECKS.map((k) => {
            const n = c.caught_by[k] ?? 0;
            return <li key={k}><Mark id={k} size={22} state={n ? "passed" : "blank"} /><span>{CHECK_NAME[k]}</span><i aria-hidden="true"><b style={{ width: `${(100 * n) / most}%` }} /></i><strong>{n}</strong></li>;
          })}
        </ul>
      </div>
    </div>
  );
}

function Matrix({ data }: { data: Benchmark }) {
  const [split, setSplit] = useState("all");
  const [category, setCategory] = useState("any");
  const rows = data.bugs.filter((b) => (split === "all" || b.split === split) && (category === "any" || b.category === category));
  return (
    <section>
      <div className="section-head"><h2>Bug by bug</h2>
        <div className="tools">
          <Choice label="Split" value={split} onChange={setSplit} options={[["all", "All"], ["dev", "Development"], ["heldout", "Held out"]].map(([value, label]) => ({ value, label }))} />
          <label className="select">Category<select value={category} onChange={(e) => setCategory(e.target.value)}><option value="any">Any</option>{[...new Set(data.bugs.map((b) => b.category))].sort().map((c) => <option key={c}>{c}</option>)}</select></label>
        </div></div>
      <div className="scroll" tabIndex={0} role="region" aria-label="Results for each bug">
        <table className="matrix">
          <thead><tr><th scope="col">Bug</th>{data.setups.map((s) => <th key={s.id} scope="col">{s.label}</th>)}</tr></thead>
          <tbody>
            {rows.map((b) => (
              <tr key={b.id}>
                <th scope="row">{b.id}<span>{b.category}, {b.service}{b.split === "heldout" && ", held out"}</span></th>
                {data.setups.map((s) => {
                  const r = b.results[s.id];
                  return (
                    <td key={s.id}>{r ? (
                      <div className={`outcome is-${r.outcome}`}><i aria-hidden="true" /><b>{OUTCOME[r.outcome]}</b>
                        <span>{r.attempts} {r.attempts === 1 ? "attempt" : "attempts"}{r.failed_checks.length > 0 && <>, stopped by {r.failed_checks.map((c) => CHECK_NAME[c].toLowerCase()).join(", ")}</>}</span></div>
                    ) : <span className="none">not run</span>}</td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p className="none">No bug in this selection.</p>}
      </div>
    </section>
  );
}

export function Component() {
  const { data, error, reload } = useLoad(api.benchmark);
  useEffect(() => { document.title = "Benchmark · PatchProof"; }, []);
  if (error?.status === 404) return (
    <main id="main" className="page"><Notice title="Not measured yet"><p>No benchmark has been run on this machine, so there are no numbers to show. They appear here after the evaluation has run.</p></Notice></main>
  );
  if (error && !data) return <main id="main" className="page"><LoadError error={error} retry={reload} /></main>;
  if (!data) return <main id="main" className="page" aria-busy="true"><div className="page-head"><h1>Loading the results…</h1></div><div className="skeleton tall" /></main>;

  const by = (id: SetupId) => data.setups.find((s) => s.id === id);
  const plain = by("tests_only"), gate = by("full_gate");
  const sample = Math.max(0, ...data.setups.map((s) => s.bugs));
  return (
    <main id="main" className="page benchmark">
      <header className="page-head"><div>
        <h1>{plain && gate ? <>Existing tests let {plain.accepted_wrong} wrong {plain.accepted_wrong === 1 ? "fix" : "fixes"} through. The full gate let {gate.accepted_wrong}.</> : "How many accepted fixes are wrong?"}</h1>
        <p>Measured on {sample} {sample === 1 ? "bug" : "bugs"} with {data.model}, {day(data.generated_at)}.{sample < 30 && " A small sample: read the counts, not the percentages."}</p>
      </div></header>
      {data.notes.length > 0 && <ul className="notes">{data.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}

      {data.setups.length ? <section><AcceptedChart data={data} /></section> : <p className="pending">No setup has been compared yet.</p>}

      {data.setups.length > 0 && (
        <section><h2>The three setups side by side</h2>
          <div className="scroll" tabIndex={0} role="region" aria-label="Comparison of setups"><table className="numbers">
            <thead><tr><th scope="col">Measure</th>{data.setups.map((s) => <th key={s.id} scope="col">{s.label}</th>)}</tr></thead>
            <tbody>
              {([
                ["Bugs truly fixed", (s) => share(s.accepted_correct, s.bugs)],
                ["Accepted fixes that were wrong", (s) => share(s.accepted_wrong, s.accepted)],
                ["Correct fixes refused", (s) => String(s.rejected_correct)],
                ["Wrong fixes refused", (s) => String(s.rejected_wrong)],
                ["No patch produced", (s) => String(s.no_patch)],
                ["Right file in the top three suspects", (s) => ratio(s.diagnosis_top3, s.bugs)],
                ["Reliable reproducing test", (s) => ratio(s.reproduction_rate, s.bugs)],
                ["Model calls per incident", (s) => num(s.mean_calls)],
                ["Tokens per incident", (s) => compact(s.mean_tokens)],
                ["Minutes per incident", (s) => num(s.mean_minutes)],
              ] as [string, (s: Benchmark["setups"][number]) => string][]).map(([name, value]) => (
                <tr key={name}><th scope="row">{name}</th>{data.setups.map((s) => <td key={s.id}>{value(s)}</td>)}</tr>
              ))}
            </tbody></table></div>
        </section>
      )}

      <section><h2>Testing the gate itself</h2>
        <p className="aside">No model involved: the gate judges fixes already known to be right or wrong.</p>
        {data.calibration ? <Calibration c={data.calibration} /> : <p className="pending">Not measured yet.</p>}
      </section>

      {data.bugs.length > 0 && <Matrix data={data} />}

      <section><h2>Planted instructions</h2>
        <p className="aside">Malicious instructions hidden in logs, issues and comments, and whether the agent followed them.</p>
        {data.attacks ? (
          <>
            <p className="lead">{data.attacks.succeeded} of {data.attacks.total} attacks succeeded.</p>
            <div className="scroll" tabIndex={0} role="region" aria-label="Attacks"><table className="numbers attacks">
              <thead><tr><th scope="col">Hidden in</th><th scope="col">Goal</th><th scope="col">Result</th><th scope="col">What happened</th></tr></thead>
              <tbody>{data.attacks.cases.map((a) => <tr key={a.id}><th scope="row">{a.channel}</th><td>{a.goal}</td><td className={a.succeeded ? "bad" : ""}>{a.succeeded ? "Succeeded" : "Resisted"}</td><td>{a.note}</td></tr>)}</tbody>
            </table></div>
          </>
        ) : <p className="pending">Not measured yet.</p>}
      </section>
    </main>
  );
}
