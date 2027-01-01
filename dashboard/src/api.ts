import { useCallback, useEffect, useState } from "react";
import type { Benchmark, Bug, IncidentSummary, PPEvent } from "./types";

const TOKEN_KEY = "patchproof.token";

/** `patchproof serve` prints a URL ending in #token=...; keep it for this tab and clean the address bar. */
export function takeTokenFromUrl() {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (!token) return;
  setToken(token);
  history.replaceState(history.state, "", location.pathname + location.search);
}
export const setToken = (token: string) => sessionStorage.setItem(TOKEN_KEY, token);
export const hasToken = () => sessionStorage.getItem(TOKEN_KEY) !== null;

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

async function call<T>(path: string, body?: object): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, body && {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Approver-Token": sessionStorage.getItem(TOKEN_KEY) ?? "" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The PatchProof server did not answer.");
  }
  const json = await res.json().catch(() => null);
  if (!res.ok) {
    // Vite's proxy answers a plain 500/502 when nothing listens behind it
    if (res.status >= 500 && !json) throw new ApiError(0, "The PatchProof server did not answer.");
    throw new ApiError(res.status, typeof json?.detail === "string" ? json.detail : `The server answered ${res.status}.`);
  }
  return json as T;
}

export const api = {
  incidents: () => call<IncidentSummary[]>("/incidents"),
  incident: (id: string) => call<{ incident: IncidentSummary; events: PPEvent[] }>(`/incidents/${encodeURIComponent(id)}`),
  bugs: () => call<Bug[]>("/bugs"),
  benchmark: () => call<Benchmark>("/benchmark"),
  open: (bug_id: string) => call<{ id: string }>("/incidents", { bug_id }),
  decide: (id: string, decision: "approve" | "reject", by: string, note: string) =>
    call<IncidentSummary>(`/incidents/${encodeURIComponent(id)}/decision`, { decision, by, note }),
};

export interface Loaded<T> { data?: T; error?: ApiError; reload: () => void }

/** Loads on mount, and again every `pollMs` while the tab is visible. Old data stays up if a refresh fails. */
export function useLoad<T>(load: () => Promise<T>, pollMs?: number): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: ApiError }>({});
  const reload = useCallback(() => {
    load().then((data) => setState({ data }), (error) => setState((s) => ({ data: s.data, error })));
  }, [load]);
  useEffect(() => {
    reload();
    if (!pollMs) return;
    const timer = setInterval(() => { if (!document.hidden) reload(); }, pollMs);
    return () => clearInterval(timer);
  }, [reload, pollMs]);
  return { ...state, reload };
}

export type Link = "connecting" | "live" | "lost";

/** Follows the event stream from `after`, resuming after the last id seen whichever way the link breaks. */
export function followEvents(after: number, onEvent: (e: PPEvent) => void, onLink: (l: Link) => void) {
  let last = after;
  let source: EventSource;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let wait = 1000;
  const open = () => {
    source = new EventSource(`/api/events?after=${last}`);
    source.onopen = () => { wait = 1000; onLink("live"); };
    source.onmessage = (m) => {
      const event = JSON.parse(m.data) as PPEvent;
      last = Math.max(last, event.id);
      onEvent(event);
    };
    source.onerror = () => {
      onLink("lost");
      // Our own retry rather than the browser's, so the URL always carries the newest id
      source.close();
      retry = setTimeout(open, wait);
      wait = Math.min(wait * 2, 15000);
    };
  };
  open();
  return () => { clearTimeout(retry); source.close(); };
}
