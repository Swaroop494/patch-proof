import type { CheckId, Stage, Status } from "./types";

export const CHECK_NAME: Record<CheckId, string> = {
  integrity: "Integrity", reproduction: "Reproduction", existing_tests: "Existing tests", replay: "Replay",
  business_rules: "Business rules", performance: "Performance", mutation: "Mutation",
};
export const STAGE_NAME: Record<Stage, string> = {
  detect: "Detect", diagnose: "Diagnose", reproduce: "Reproduce", patch: "Patch", verify: "Verify", review: "Review",
};
export const STATUS_NAME: Record<Status, string> = {
  running: "Running", awaiting_approval: "Awaiting approval", approved: "Approved", rejected: "Rejected",
  handed_over: "Handed to a human", failed: "Run broke",
};

export const count = (n: number) => n.toLocaleString("en-GB");
export const compact = (n: number) =>
  n < 10000 ? count(Math.round(n)) : new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 }).format(n);
export const num = (n: number) => n.toLocaleString("en-GB", { maximumFractionDigits: n < 10 ? 2 : 1 });

export function duration(ms: number) {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = Math.round(ms / 100) / 10;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m} min ${String(Math.floor(s % 60)).padStart(2, "0")} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
export const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB");
export const day = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
/** "4 of 10 (40%)": a share never appears without its count. */
export const share = (n: number, of: number) => (of ? `${n} of ${of} (${Math.round((100 * n) / of)}%)` : "none");
