import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";
import type { IncidentSummary, PPEvent } from "../src/types";
import { reduce } from "../src/view.ts";
import { BENCHMARK, BUGS, PLOTS, record, story, type Beat } from "./stories.ts";

const TOKEN = "mock";

/** Serves docs/CONTRACT.md from memory. `#token=mock` in the URL allows writing. */
export function mockApi(): Plugin {
  return {
    name: "patchproof-mock-api",
    configureServer(server) {
      let lastId = 0;
      const nextId = () => ++lastId;
      const logs = new Map<string, PPEvent[]>();
      const readers = new Set<ServerResponse>();
      const old = (n: number, ago: number, beats: Beat[]) => logs.set(`INC-000${n}`, record(`INC-000${n}`, beats, ago * 3.6e6, nextId));

      const send = (res: ServerResponse, e: PPEvent) => res.write(`id: ${e.id}\ndata: ${JSON.stringify(e)}\n\n`);
      const append = (id: string, beat: Omit<Beat, "wait">) => {
        const log = logs.get(id)!;
        const e = { id: nextId(), incident_id: id, seq: log.length + 1, ts: new Date().toISOString(), stage: beat.stage, type: beat.type, data: beat.data } as PPEvent;
        log.push(e);
        readers.forEach((r) => send(r, e));
      };
      const play = (id: string, beats: Beat[]) => {
        logs.set(id, []);
        const next = (i: number) => { if (i < beats.length) setTimeout(() => { append(id, beats[i]); next(i + 1); }, beats[i].wait).unref(); };
        next(0);
      };
      const summary = (id: string): IncidentSummary => {
        const log = logs.get(id)!;
        const v = reduce(log);
        const a = v.attempts.at(-1);
        const opened = log[0]?.ts ?? new Date().toISOString();
        const done = !["running", "awaiting_approval"].includes(v.status);
        return {
          id, title: v.opened?.title ?? "Reading the signals", service: v.opened?.service ?? "shop", severity: v.opened?.severity ?? "medium", status: v.status, stage: v.stage,
          attempt: a?.n ?? 1, max_attempts: 3, opened_at: opened, closed_at: done ? v.lastAt! : null, recorded: id === "INC-0002",
          checks_passed: Object.values(a?.checks ?? {}).filter((c) => c.state === "passed").length, tokens: v.tokens, model_calls: v.modelCalls,
          duration_s: (Date.parse(v.lastAt ?? opened) - Date.parse(opened)) / 1000,
        };
      };

      old(1, 71, story(PLOTS.slowSearch, "rejected", ["right"]));
      old(2, 50, story(PLOTS.oversell, "approved", ["wrong", "right"]));
      old(3, 29, story(PLOTS.slowSearch, "handed_over", ["wrong", "wrong", "wrong"]));
      old(4, 26, story(PLOTS.slowSearch, "failed", []));
      old(5, 5, story(PLOTS.slowSearch, "approved", ["right"]));
      old(6, 1, story(PLOTS.oversell, "awaiting", ["wrong", "weak_test"]));
      play("INC-0007", story(PLOTS.oversell, "awaiting", ["wrong", "weak_test"]));

      const reply = (res: ServerResponse, status: number, body: unknown) => { res.writeHead(status, { "Content-Type": "application/json" }); res.end(JSON.stringify(body)); };
      const read = async (req: IncomingMessage) => { let s = ""; for await (const c of req) s += c; return JSON.parse(s || "{}"); };

      server.middlewares.use("/api", async (req, res) => {
        const url = new URL(req.url!, "http://mock");
        const [, root, id, action] = url.pathname.split("/");
        if (req.method === "POST" && req.headers["x-approver-token"] !== TOKEN) return reply(res, 401, { detail: "The approver token is missing or wrong." });
        if (root === "events") {
          res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
          const after = +(req.headers["last-event-id"] ?? url.searchParams.get("after") ?? 0);
          res.write(": hello\n\n");
          [...logs.values()].flat().filter((e) => e.id > after).sort((a, b) => a.id - b.id).forEach((e) => send(res, e));
          readers.add(res);
          req.on("close", () => readers.delete(res));
          return;
        }
        if (root === "bugs") return reply(res, 200, BUGS);
        if (root === "benchmark") return reply(res, 200, BENCHMARK);
        if (root === "health") return reply(res, 200, { status: "ok", model: "mock/demo-model", docker: false, live: false });
        if (root !== "incidents") return reply(res, 404, { detail: "Not found" });
        if (!id && req.method === "POST") {
          const { bug_id } = await read(req);
          const fresh = `INC-${String(logs.size + 1).padStart(4, "0")}`;
          play(fresh, story(bug_id === "slow-search" ? PLOTS.slowSearch : PLOTS.oversell, "awaiting", ["wrong", "right"]));
          return reply(res, 202, { id: fresh });
        }
        if (!id) return reply(res, 200, [...logs.keys()].map(summary).reverse());
        if (!logs.has(id)) return reply(res, 404, { detail: `No incident ${id}` });
        if (action === "decision") {
          if (summary(id).status !== "awaiting_approval") return reply(res, 409, { detail: "This incident is not awaiting approval." });
          const { decision, by, note } = await read(req);
          append(id, { stage: "review", type: "decision", data: { decision, by, note } });
          append(id, { stage: "review", type: "stage.finished", data: { ok: decision === "approve", summary: decision === "approve" ? "Approved" : "Rejected" } });
          if (decision === "approve") setTimeout(() => append(id, { stage: "review", type: "deployed", data: { ok: true, summary: "The same traffic raises no alarm any more." } }), 4000);
          return reply(res, 200, summary(id));
        }
        reply(res, 200, { incident: summary(id), events: logs.get(id) });
      });
    },
  };
}
