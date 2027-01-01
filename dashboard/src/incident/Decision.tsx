import { useEffect, useRef, useState } from "react";
import { api, hasToken, type ApiError } from "../api";
import { gsap } from "../motion";
import { Dialog } from "../ui";

const THRESHOLD = 0.85;
const NAME_KEY = "patchproof.approver";

/** The human's turn. Holding fills the button; letting go past the threshold approves. */
export function Decision({ id, onDecided }: { id: string; onDecided: () => void }) {
  const [by, setBy] = useState(localStorage.getItem(NAME_KEY) ?? "");
  const [note, setNote] = useState("");
  const [load, setLoad] = useState(0);
  const [sending, setSending] = useState<"approve" | "reject" | null>(null);
  const [asking, setAsking] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState("");
  const force = useRef({ v: 0 });
  const name = useRef<HTMLInputElement>(null);
  const holding = useRef(false);

  const push = (to: number, seconds: number) => gsap.to(force.current, {
    v: to, duration: seconds, ease: to ? "power1.inOut" : "power2.out", overwrite: true,
    onUpdate: () => setLoad(force.current.v),
  });
  useEffect(() => () => { gsap.killTweensOf(force.current); }, []);

  async function send(decision: "approve" | "reject") {
    setSending(decision);
    setError("");
    localStorage.setItem(NAME_KEY, by.trim());
    try {
      await api.decide(id, decision, by.trim(), note.trim());
      setAsking(null);
      onDecided();
    } catch (e) {
      setError((e as ApiError).message);
      push(0, 0.5);
    }
    setSending(null);
  }
  function named() {
    if (by.trim()) return true;
    setError("Add your name first. It goes on the record.");
    name.current?.focus();
    return false;
  }
  function down() {
    if (sending || holding.current || !named()) return;
    setError("");
    holding.current = true;
    push(1, 0.95);
  }
  function up(approve = true) {
    if (!holding.current) return;
    holding.current = false;
    if (approve && force.current.v >= THRESHOLD) { gsap.killTweensOf(force.current); void send("approve"); }
    else push(0, 0.45);
  }

  if (!hasToken()) return (
    <section className="decision is-locked">
      <h2>All seven checks passed. A person decides now.</h2>
      <p>This tab is read-only because it has no approver token. Open the link that <code>patchproof serve</code> printed, or paste the token under “Read-only” at the top.</p>
    </section>
  );
  const label = sending === "approve" ? "Merging…" : load >= THRESHOLD ? "Let go to approve" : load > 0.02 ? "Keep holding…" : "Hold to approve";
  return (
    <section className="decision" aria-label="Your decision">
      <div><h2>All seven checks passed. You decide.</h2>
        <p>Read the diff first. Approving merges the patch in your name; the agent cannot do that itself.</p></div>
      <label>Your name<input ref={name} value={by} autoComplete="name" onChange={(e) => setBy(e.target.value)} /></label>
      <div className="decision-acts">
        <button type="button" className={`hold${load >= THRESHOLD ? " is-loaded" : ""}`} disabled={sending !== null}
          style={{ "--load": load } as React.CSSProperties} aria-describedby="hold-help"
          onPointerDown={(e) => { if (e.button === 0) { e.currentTarget.setPointerCapture(e.pointerId); down(); } }}
          onPointerUp={() => up()} onPointerCancel={() => up(false)} onBlur={() => up(false)} onContextMenu={(e) => e.preventDefault()}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (!e.repeat) down(); } if (e.key === "Escape") up(false); }}
          onKeyUp={(e) => { if (e.key === "Enter" || e.key === " ") up(); }}>
          <span>{label}</span>
        </button>
        <button type="button" className="quiet" onClick={() => named() && setAsking("approve")}>Approve without holding</button>
        <button type="button" className="quiet" onClick={() => named() && setAsking("reject")}>Reject</button>
      </div>
      <p id="hold-help" className="sr">Hold Enter, Space or the pointer for about a second, then let go. Escape cancels.</p>
      <p className="error" role="alert">{!asking && error}</p>
      {asking && (
        <Dialog title={asking === "approve" ? "Approve this patch?" : "Reject this patch"} onClose={() => { setAsking(null); setError(""); }}>
          <form onSubmit={(e) => { e.preventDefault(); void send(asking); }}>
            <p>{asking === "approve" ? `The patch is merged in the name of ${by.trim()}.` : "The patch is dropped and the incident closes. Say why, so the next person does not have to guess."}</p>
            <label>{asking === "approve" ? "Note (optional)" : "What is wrong with it?"}
              <textarea rows={4} autoFocus required={asking === "reject"} value={note} onChange={(e) => setNote(e.target.value)} /></label>
            <p className="error" role="alert">{error}</p>
            <button className="button is-main" disabled={sending !== null}>{sending ? "Recording…" : asking === "approve" ? "Approve" : "Reject the patch"}</button>
          </form>
        </Dialog>
      )}
    </section>
  );
}
