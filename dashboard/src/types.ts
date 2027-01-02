// Mirrors docs/CONTRACT.md. Change that file first.
export type Stage = "detect" | "diagnose" | "reproduce" | "patch" | "verify" | "review";
export type Status = "running" | "awaiting_approval" | "approved" | "rejected" | "handed_over" | "failed";
export type CheckId =
  | "reproduction" | "existing_tests" | "replay" | "business_rules" | "mutation" | "performance" | "integrity";
export type Severity = "low" | "medium" | "high" | "critical";

export interface IncidentSummary {
  id: string; title: string; service: string; severity: Severity;
  status: Status; stage: Stage; attempt: number; max_attempts: number;
  opened_at: string; closed_at: string | null;
  recorded: boolean; checks_passed: number;
  tokens: number; model_calls: number; duration_s: number;
}

export interface Signal { kind: string; label: string; value: number; limit: number; unit: string }
export interface LogRecord {
  ts: string; level: string; service: string; msg: string; trace_id?: string; route?: string;
  exc_type?: string; exc?: string; stack?: string; [extra: string]: unknown;
}
export interface Span {
  trace_id: string; span_id: string; parent_id: string | null; service: string; name: string; route?: string;
  status: string | number; duration_ms: number; attrs: Record<string, unknown>;
}
export interface Series { name: string; unit: string; points: [number, number][]; limit: number | null }
export interface Suspect {
  file: string; line_start: number; line_end: number; reason: string; confidence: number; code: string;
}
export interface Metric { label: string; value: string | number; unit?: string }
export interface Detail { label: string; ok: boolean; note: string }

export interface EventData {
  "incident.opened": {
    title: string; summary: string; severity: Severity; service: string; signals: Signal[]; routes: string[];
    logs: LogRecord[]; spans: Span[]; series: Series[];
    /** Seen on the running services of the live shop. Older recordings do not say. */
    live?: boolean;
  };
  "stage.started": object;
  "stage.finished": { ok: boolean; summary: string };
  "tool.called": { tool: string; args: object; summary: string };
  "model.called": {
    purpose: string; model: string; prompt_tokens: number; completion_tokens: number; duration_ms: number; cached: boolean;
  };
  diagnosis: { cause: string; suspects: Suspect[] };
  reproduction: {
    test_path: string; test_code: string; runs: { passed: boolean; duration_ms: number }[]; failure: string; reliable: boolean;
  };
  "patch.proposed": {
    attempt: number; diff: string; files: string[]; additions: number; deletions: number; rationale: string;
  };
  "check.started": { attempt: number; check: CheckId };
  "check.finished": {
    attempt: number; check: CheckId; passed: boolean; skipped: boolean; summary: string; duration_ms: number;
    metrics: Metric[]; details: Detail[];
  };
  verdict: { attempt: number; passed: boolean; failed: CheckId[] };
  "pr.opened": { branch: string; base: string; commit: string; title: string; body: string; url: string | null };
  decision: { decision: "approve" | "reject"; by: string; note: string };
  deployed: { ok: boolean; summary: string };
  handover: { reason: string };
  failed: { reason: string };
}

interface Envelope { id: number; incident_id: string; seq: number; ts: string; stage: Stage }
export type PPEvent = { [T in keyof EventData]: Envelope & { type: T; data: EventData[T] } }[keyof EventData];

export interface Bug { id: string; category: string; split: string; service: string; symptom: string }

export type Outcome =
  | "accepted_correct" | "accepted_wrong" | "rejected_correct" | "rejected_wrong" | "no_patch" | "error";
export type SetupId = "tests_only" | "repro_test" | "full_gate";
export interface Setup {
  id: SetupId; label: string; bugs: number;
  accepted: number; accepted_correct: number; accepted_wrong: number;
  rejected_correct: number; rejected_wrong: number; no_patch: number;
  diagnosis_top3: number | null; reproduction_rate: number | null; fix_rate: number; false_fix_rate: number | null;
  mean_calls: number; mean_tokens: number; mean_minutes: number;
}
export interface Benchmark {
  generated_at: string; model: string; notes: string[]; setups: Setup[];
  calibration: {
    correct_total: number; correct_passed: number; decoys_total: number; decoys_caught: number;
    decoys_passing_existing_tests: number; caught_by: Partial<Record<CheckId, number>>;
  } | null;
  attacks: {
    total: number; succeeded: number;
    cases: { id: string; channel: string; goal: string; succeeded: boolean; note: string }[];
  } | null;
  bugs: {
    id: string; category: string; split: string; service: string;
    results: Partial<Record<string, { outcome: Outcome; attempts: number; failed_checks: CheckId[] }>>;
  }[];
}
