import { describe, expect, test } from "vitest";
import type { CheckId, EventData, PPEvent, Stage } from "./types";
import { CHECKS, merge, reduce, replayTimes } from "./view";

let seq = 0;
const ev = <T extends keyof EventData>(type: T, data: EventData[T], stage: Stage = "verify") => {
  seq += 1;
  return { id: seq + 100, incident_id: "INC-1", seq, ts: new Date(seq * 1000).toISOString(), stage, type, data } as PPEvent;
};
const begin = (attempt: number, check: CheckId) => ev("check.started", { attempt, check });
const end = (attempt: number, check: CheckId, state: "passed" | "failed" | "skipped") => ev("check.finished", {
  attempt, check, passed: state === "passed", skipped: state === "skipped", summary: state, duration_ms: 1, metrics: [], details: [],
});
const verdict = (attempt: number, failed: CheckId[] = []) => ev("verdict", { attempt, passed: !failed.length, failed });
const patch = (attempt: number) => ev("patch.proposed", { attempt, diff: "", files: [], additions: 0, deletions: 0, rationale: `try ${attempt}` }, "patch");
const proof = (attempt: number) => CHECKS.flatMap((c) => [begin(attempt, c), end(attempt, c, "passed")]);

describe("merge", () => {
  test("gives one log whatever the order and however often events arrive", () => {
    const log = [patch(1), ...proof(1), verdict(1)];
    const messy = merge(merge([], [...log].reverse()), [log[3], log[0], log[3]]);
    expect(messy).toEqual(log);
    expect(reduce(messy)).toEqual(reduce(log));
  });
});

describe("reduce", () => {
  test("keeps each attempt apart and shows the retry as the current one", () => {
    const view = reduce([patch(1), begin(1, "integrity"), end(1, "integrity", "failed"), end(1, "mutation", "skipped"), verdict(1, ["integrity"]), patch(2), begin(2, "integrity")]);
    expect(view.attempts.map((a) => a.n)).toEqual([1, 2]);
    expect(view.attempts[0].checks.integrity?.state).toBe("failed");
    expect(view.attempts[0].checks.mutation?.state).toBe("skipped");
    expect(view.attempts[1].checks).toEqual({ integrity: { state: "running" } });
  });

  test("starts the marks again when the same attempt is judged a second time", () => {
    const first = [patch(1), ...proof(1).slice(0, -1), end(1, "mutation", "failed"), verdict(1, ["mutation"])];
    const again = [...first, begin(1, "integrity")];
    expect(reduce(first).attempts[0].round).toBe(1);
    expect(reduce(again).attempts).toHaveLength(1);
    expect(reduce(again).attempts[0]).toMatchObject({ round: 2, checks: { integrity: { state: "running" } }, verdict: undefined });
    expect(reduce([...first, ...proof(1), verdict(1)]).attempts[0].checks.mutation?.state).toBe("passed");
  });

  test("reopens later stages when a retry goes back", () => {
    const view = reduce([ev("stage.started", {}, "patch"), ev("stage.finished", { ok: true, summary: "" }, "patch"), ev("stage.started", {}, "verify"), ev("stage.finished", { ok: false, summary: "no" }, "verify"), ev("stage.started", {}, "patch")]);
    expect(view.stages.patch.state).toBe("running");
    expect(view.stages.verify.state).toBe("waiting");
  });

  test("tells a handover from a run that broke", () => {
    const gaveUp = reduce([ev("stage.started", {}), ev("handover", { reason: "three tries" })]);
    const broke = reduce([ev("stage.started", {}), ev("failed", { reason: "no model" })]);
    expect([gaveUp.status, gaveUp.stopped?.kind]).toEqual(["handed_over", "handover"]);
    expect([broke.status, broke.stopped?.kind]).toEqual(["failed", "failed"]);
    expect(broke.stages.verify.state).toBe("failed");
  });

  test("adds up tokens, and follows approval", () => {
    const call = { purpose: "x", model: "m", prompt_tokens: 10, completion_tokens: 5, duration_ms: 1, cached: false };
    const pr = ev("pr.opened", { branch: "b", base: "main", commit: "c", title: "t", body: "", url: null }, "review");
    const log = [ev("model.called", call), ev("model.called", call), pr];
    expect(reduce(log)).toMatchObject({ tokens: 30, modelCalls: 2, status: "awaiting_approval" });
    const approved = [...log, ev("decision", { decision: "approve", by: "A", note: "" }, "review")];
    expect(reduce(approved).status).toBe("approved");
    expect(reduce(approved).deployed).toBeUndefined();
    const live = reduce([...approved, ev("deployed", { ok: false, summary: "still failing" }, "review")]);
    expect(live).toMatchObject({ status: "approved", deployed: { ok: false } });
  });
});

test("replay shortens long waits and keeps the order", () => {
  const at = (s: number) => ({ ...patch(1), ts: new Date(s * 1000).toISOString() });
  expect(replayTimes([at(0), at(0), at(0.5), at(600)])).toEqual([0, 120, 620, 2020]);
});
