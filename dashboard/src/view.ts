import type { CheckId, EventData, PPEvent, Stage, Status } from "./types";

export const STAGES: Stage[] = ["detect", "diagnose", "reproduce", "patch", "verify", "review"];
/** Gate order, cheapest first. Checks of one phase may finish in any order. */
export const CHECKS: CheckId[] = [
  "integrity", "reproduction", "existing_tests", "replay", "business_rules", "performance", "mutation",
];

export interface CheckView {
  state: "running" | "passed" | "failed" | "skipped";
  result?: EventData["check.finished"];
}
export interface Attempt {
  n: number;
  /** 2 when the same patch is judged again with a stronger test. */
  round: number;
  patch?: EventData["patch.proposed"];
  checks: Partial<Record<CheckId, CheckView>>;
  verdict?: EventData["verdict"];
}
export interface StageView { state: "waiting" | "running" | "done" | "failed"; summary: string; started?: string; finished?: string }
export type LedgerEntry = { id: number; ts: string; stage: Stage } & (
  | { kind: "tool"; data: EventData["tool.called"] }
  | { kind: "model"; data: EventData["model.called"] }
);
export interface View {
  status: Status;
  stage: Stage;
  opened?: EventData["incident.opened"];
  openedAt?: string;
  lastAt?: string;
  stages: Record<Stage, StageView>;
  diagnosis?: EventData["diagnosis"];
  /** More than one when the agent had to strengthen its test. The last one counts. */
  reproductions: EventData["reproduction"][];
  attempts: Attempt[];
  ledger: LedgerEntry[];
  tokens: number;
  modelCalls: number;
  pr?: EventData["pr.opened"];
  decision?: EventData["decision"];
  /** How the approved patch did in the live shop. Missing when no live shop runs. */
  deployed?: EventData["deployed"];
  /** Why the run stopped without a proven patch: the agent gave up, or the run itself broke. */
  stopped?: { kind: "handover" | "failed"; reason: string };
}

const newer = (a: PPEvent, b: PPEvent) => a.seq - b.seq;

/** Merges events that may arrive twice or out of order into one clean log. */
export function merge(log: PPEvent[], incoming: PPEvent[]): PPEvent[] {
  const bySeq = new Map(log.map((e) => [e.seq, e]));
  for (const e of incoming) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort(newer);
}

/** The whole screen is a function of the log: live, reload and replay all go through here. Expects a merged log. */
export function reduce(events: PPEvent[]): View {
  const view: View = {
    status: "running", stage: "detect", reproductions: [], attempts: [], ledger: [], tokens: 0, modelCalls: 0,
    stages: Object.fromEntries(STAGES.map((s) => [s, { state: "waiting", summary: "" }])) as Record<Stage, StageView>,
  };
  const attempt = (n: number) => {
    let found = view.attempts.find((a) => a.n === n);
    if (!found) view.attempts.push(found = { n, round: 1, checks: {} });
    return found;
  };

  for (const e of events) {
    view.lastAt = e.ts;
    switch (e.type) {
      case "incident.opened":
        view.opened = e.data;
        view.openedAt = e.ts;
        break;
      case "stage.started":
        view.stage = e.stage;
        view.stages[e.stage] = { state: "running", summary: "", started: e.ts };
        // A retry goes back to an earlier stage, so what came after it is open again
        for (const later of STAGES.slice(STAGES.indexOf(e.stage) + 1)) view.stages[later] = { state: "waiting", summary: "" };
        break;
      case "stage.finished":
        view.stages[e.stage] = {
          ...view.stages[e.stage], state: e.data.ok ? "done" : "failed", summary: e.data.summary, finished: e.ts,
        };
        break;
      case "tool.called":
        view.ledger.push({ id: e.seq, ts: e.ts, stage: e.stage, kind: "tool", data: e.data });
        break;
      case "model.called":
        view.ledger.push({ id: e.seq, ts: e.ts, stage: e.stage, kind: "model", data: e.data });
        view.modelCalls += 1;
        view.tokens += e.data.prompt_tokens + e.data.completion_tokens;
        break;
      case "diagnosis": view.diagnosis = e.data; break;
      case "reproduction": view.reproductions.push(e.data); break;
      case "patch.proposed": attempt(e.data.attempt).patch = e.data; break;
      case "check.started": {
        const a = attempt(e.data.attempt);
        // Integrity always goes first: if this attempt already has results, the whole gate is running again
        if (e.data.check === "integrity" && Object.keys(a.checks).length) {
          a.round += 1;
          a.checks = {};
          a.verdict = undefined;
        }
        a.checks[e.data.check] = { state: "running" };
        break;
      }
      case "check.finished":
        attempt(e.data.attempt).checks[e.data.check] = {
          state: e.data.skipped ? "skipped" : e.data.passed ? "passed" : "failed", result: e.data,
        };
        break;
      case "verdict": attempt(e.data.attempt).verdict = e.data; break;
      case "pr.opened":
        view.pr = e.data;
        view.status = "awaiting_approval";
        break;
      case "decision":
        view.decision = e.data;
        view.status = e.data.decision === "approve" ? "approved" : "rejected";
        break;
      case "deployed": view.deployed = e.data; break;
      case "handover":
      case "failed":
        view.stopped = { kind: e.type, reason: e.data.reason };
        view.status = e.type === "failed" ? "failed" : "handed_over";
        // Nothing is running any more, whatever was under way when it stopped
        for (const s of STAGES) if (view.stages[s].state === "running") view.stages[s] = { ...view.stages[s], state: "failed" };
        break;
    }
  }
  return view;
}

/** Recorded gaps, with long waits shortened, as the time in ms at which each event plays. */
export function replayTimes(events: PPEvent[], maxGap = 1400, minGap = 120): number[] {
  let t = 0;
  return events.map((e, i) => {
    if (i) t += Math.min(maxGap, Math.max(minGap, Date.parse(e.ts) - Date.parse(events[i - 1].ts)));
    return t;
  });
}
