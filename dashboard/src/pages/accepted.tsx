import { useState } from "react";
import { count } from "../format";
import type { Benchmark, Outcome } from "../types";

/** One small bar for every fix a setup accepted: wrong ones to the left of the line, correct ones to the right. */
export function AcceptedChart({ data }: { data: Benchmark }) {
  const [over, setOver] = useState("");
  const most = (k: "accepted_wrong" | "accepted_correct") => Math.max(1, ...data.setups.map((s) => s[k]));
  const wrong = most("accepted_wrong"), correct = most("accepted_correct");
  const side = (setup: string, outcome: Outcome, n: number, units: number) => {
    const ids = data.bugs.filter((b) => b.results[setup]?.outcome === outcome).map((b) => b.id);
    return (
      <div className={`ingots is-${outcome}`}>
        {Array.from({ length: n }, (_, i) => (
          <i key={i} style={{ width: `${100 / units}%` }} onPointerEnter={() => setOver(ids[i] ? `${ids[i]}: ${outcome === "accepted_wrong" ? "a wrong fix was accepted" : "a correct fix was accepted"}` : "")} />
        ))}
      </div>
    );
  };
  return (
    <figure className="accepted" style={{ "--wrong": wrong, "--correct": correct } as React.CSSProperties} onPointerLeave={() => setOver("")}>
      <div className="accepted-key"><span className="key-wrong">Accepted, but wrong</span><span className="key-correct">Accepted and correct</span></div>
      {data.setups.map((s) => (
        <div key={s.id} className="accepted-row">
          <div className="accepted-label"><b>{s.label}</b><span>{count(s.accepted)} of {count(s.bugs)} bugs got an accepted fix</span></div>
          <strong className="n-wrong">{s.accepted_wrong}<span className="sr"> accepted but wrong</span></strong>
          {side(s.id, "accepted_wrong", s.accepted_wrong, wrong)}
          {side(s.id, "accepted_correct", s.accepted_correct, correct)}
          <strong className="n-correct">{s.accepted_correct}<span className="sr"> accepted and correct</span></strong>
        </div>
      ))}
      <figcaption>{over || "Each small bar is one accepted fix, judged afterwards by tests the agent never saw."}</figcaption>
    </figure>
  );
}
