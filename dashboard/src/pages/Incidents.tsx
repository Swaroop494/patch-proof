import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api, hasToken, useLoad, type ApiError } from "../api";
import { STATUS_NAME, STAGE_NAME, compact, day, duration } from "../format";
import { Mark } from "../marks";
import { gsap, reducedMotion, useGSAP } from "../motion";
import type { IncidentSummary, Severity, Status } from "../types";
import { Choice, Dialog, LoadError, Notice } from "../ui";
import { CHECKS } from "../view";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];
const GROUPS: Record<string, Status[]> = {
  all: ["running", "awaiting_approval", "approved", "rejected", "handed_over", "failed"],
  open: ["running", "awaiting_approval"], approved: ["approved"], stopped: ["rejected", "handed_over", "failed"],
};

/** The summary says how many checks passed, not which: only a full set is shown by name. */
function Strip({ i }: { i: IncidentSummary }) {
  const refused = i.status === "rejected" || i.status === "handed_over";
  const text = `${i.checks_passed} of 7 checks passed${i.status === "approved" ? ", approved" : ""}${refused ? ", refused" : ""}`;
  return (
    <span className={`strip${refused ? " is-refused" : ""}`} role="img" aria-label={text}>
      {CHECKS.map((c, n) => i.checks_passed === 7
        ? <Mark key={c} id={c} size={23} />
        : <i key={c} className={n < i.checks_passed ? "is-passed" : ""} />)}
      {i.status === "approved" ? <Mark id="approver" size={23} /> : <i className={i.status === "awaiting_approval" ? "is-yours" : ""} />}
    </span>
  );
}

function OpenIncident({ onClose }: { onClose: () => void }) {
  const { data: bugs, error, reload } = useLoad(api.bugs);
  const [picked, setPicked] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState("");
  const navigate = useNavigate();
  const needle = text.trim().toLowerCase();
  const shown = bugs?.filter((b) => `${b.id} ${b.category} ${b.service} ${b.symptom}`.toLowerCase().includes(needle));
  async function send() {
    setSending(true);
    setProblem("");
    try {
      const { id } = await api.open(picked);
      navigate(`/incidents/${id}`, { viewTransition: true });
    } catch (e) {
      setProblem((e as ApiError).message);
      setSending(false);
    }
  }
  return (
    <Dialog title="Open a new incident" onClose={onClose}>
      <p>Pick a fault. It is put into the demo shop, and the agent starts from what the shop then shows.</p>
      {error ? <LoadError error={error} retry={reload} /> : (
        <form onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <input type="search" placeholder="Filter by symptom, service or kind" aria-label="Filter faults" value={text} onChange={(e) => setText(e.target.value)} autoFocus />
          <fieldset className="bugs">
            <legend className="sr">Faults</legend>
            {!shown && <div className="skeleton tall" />}
            {shown && [...Map.groupBy(shown, (b) => b.category)].map(([category, list]) => (
              <div key={category}><h3>{category}</h3>
                {list.map((b) => (
                  <label key={b.id}><input type="radio" name="bug" value={b.id} checked={picked === b.id} onChange={() => setPicked(b.id)} />
                    <span><b>{b.symptom}</b> {b.service}{b.split === "heldout" && ", held out"}</span></label>
                ))}</div>
            ))}
            {shown && !shown.length && <p className="none">No fault matches.</p>}
          </fieldset>
          {!hasToken() && <p className="aside">This tab is read-only: starting a run needs the approver token from <code>patchproof serve</code>.</p>}
          <p className="error" role="alert">{problem}</p>
          <button className="button is-main" disabled={!picked || sending || !hasToken()}>{sending ? "Injecting the fault…" : "Inject it and watch"}</button>
        </form>
      )}
    </Dialog>
  );
}

export function Component() {
  const { data, error, reload } = useLoad(api.incidents, 4000);
  const entered = (useLocation().state as { entered?: string } | null)?.entered;
  const [group, setGroup] = useState("all");
  const [severity, setSeverity] = useState("any");
  const [text, setText] = useState("");
  const [opening, setOpening] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLOListElement>(null);

  const rows = useMemo(() => {
    const needle = text.trim().toLowerCase();
    return data?.filter((i) => GROUPS[group].includes(i.status) && (severity === "any" || i.severity === severity)
      && `${i.id} ${i.title} ${i.service}`.toLowerCase().includes(needle));
  }, [data, group, severity, text]);

  useEffect(() => { document.title = "Incidents · PatchProof"; }, []);
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).closest("input, textarea, dialog")) return;
      if (e.key === "/") { e.preventDefault(); search.current?.focus(); }
      if (e.key === "n") { e.preventDefault(); setOpening(true); }
      if ((e.key === "ArrowDown" || e.key === "j") && !list.current?.contains(document.activeElement)) {
        e.preventDefault(); list.current?.querySelector("a")?.focus();
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  const walk = (e: KeyboardEvent) => {
    const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const links = [...list.current!.querySelectorAll("a")];
    links[links.indexOf(document.activeElement as HTMLAnchorElement) + step]?.focus();
  };

  const loaded = data !== undefined;
  useGSAP(() => {
    if (!loaded || reducedMotion()) return;
    gsap.from("li", { opacity: 0, y: 14, duration: 0.5, stagger: 0.035, clearProps: "all" });
    if (entered) gsap.from(".is-entered .strip > *", { opacity: 0, scale: 0.6, duration: 0.4, stagger: 0.05, delay: 0.3, clearProps: "all" });
  }, { dependencies: [loaded], scope: list });

  return (
    <main id="main" className="page register">
      <header className="page-head">
        <div><h1>Incidents</h1><p>Every failure PatchProof worked on, and how its patch held up.</p></div>
        <button type="button" className="button is-main" onClick={() => setOpening(true)}>Open a new incident</button>
      </header>
      <div className="filters">
        <Choice label="Status" value={group} onChange={setGroup} options={Object.entries({ all: "All", open: "Open", approved: "Approved", stopped: "Not merged" }).map(([value, name]) => ({
          value, label: <>{name} <em>{data?.filter((i) => GROUPS[value].includes(i.status)).length ?? ""}</em></>,
        }))} />
        <label className="select">Severity<select value={severity} onChange={(e) => setSeverity(e.target.value)}>
          <option value="any">Any</option>{SEVERITIES.map((s) => <option key={s}>{s}</option>)}</select></label>
        <input ref={search} type="search" placeholder="Number, title or service" aria-label="Search the incidents" value={text} onChange={(e) => setText(e.target.value)} />
        <p className="keys"><kbd>/</kbd> search <kbd>↑</kbd><kbd>↓</kbd> move <kbd>n</kbd> new</p>
      </div>
      {error && !data ? <LoadError error={error} retry={reload} /> : (
        <div className="plate">
          {error && <p className="stale" role="status">{error.message} Showing what was last loaded.</p>}
          <div className="plate-head" aria-hidden="true"><span>Incident</span><span>Checks</span><span>Status</span><span>Severity</span><span>Opened</span><span>Time</span><span>Cost</span></div>
          {!rows ? <div aria-busy="true" aria-label="Loading the incidents">{[...Array(6)].map((_, n) => <div key={n} className="skeleton row-skeleton" />)}</div>
            : !data!.length ? <Notice title="No incidents yet"><p>Open an incident to put a fault into the demo shop and watch the agent work on it.</p></Notice>
            : !rows.length ? <Notice title="No incident matches"><button type="button" className="button" onClick={() => { setGroup("all"); setSeverity("any"); setText(""); }}>Clear the filters</button></Notice>
            : (
              <ol ref={list} onKeyDown={walk}>
                {rows.map((i) => (
                  <li key={i.id} className={i.id === entered ? "is-entered" : ""}>
                    <Link to={`/incidents/${i.id}`} viewTransition>
                      <span className="entry"><b>{i.title}</b><em>{i.id}, {i.service}{i.recorded && ", recorded"}</em></span>
                      <Strip i={i} />
                      <span className={`status is-${i.status}`}>{STATUS_NAME[i.status]}<em>{i.status === "running" ? `${STAGE_NAME[i.stage]}, ` : ""}attempt {i.attempt} of {i.max_attempts}</em></span>
                      <span className={`severity is-${i.severity}`}>{i.severity}</span>
                      <span className="num">{day(i.opened_at)}</span>
                      <span className="num">{duration(i.duration_s * 1000)}</span>
                      <span className="num">{compact(i.tokens)} tokens<em>{i.model_calls} calls</em></span>
                    </Link>
                  </li>
                ))}
              </ol>
            )}
        </div>
      )}
      {opening && <OpenIncident onClose={() => setOpening(false)} />}
    </main>
  );
}
