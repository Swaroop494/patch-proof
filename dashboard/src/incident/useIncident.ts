import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, followEvents, type ApiError, type Link } from "../api";
import { gsap } from "../motion";
import type { IncidentSummary, PPEvent } from "../types";
import { merge, replayTimes } from "../view";

/** One incident: its summary, and its log as the server tells it. */
export function useIncident(id: string) {
  const [summary, setSummary] = useState<IncidentSummary>();
  const [log, setLog] = useState<PPEvent[]>([]);
  const [link, setLink] = useState<Link>("connecting");
  const [error, setError] = useState<ApiError>();
  const [tries, setTries] = useState(0);

  useEffect(() => {
    let stop = () => {};
    let gone = false;
    setError(undefined);
    api.incident(id).then(({ incident, events }) => {
      if (gone) return;
      setSummary(incident);
      setLog(merge([], events));
      // An approved repair still has to go live, which takes a moment
      const settled = incident.recorded || !["running", "awaiting_approval", "approved"].includes(incident.status);
      if (settled) return setLink("live");
      stop = followEvents(Math.max(0, ...events.map((e) => e.id)), (e) => {
        if (e.incident_id === id) setLog((old) => merge(old, [e]));
      }, setLink);
    }, (e) => { if (!gone) setError(e); });
    return () => { gone = true; stop(); };
  }, [id, tries]);

  return { summary, log, link, error, retry: useCallback(() => setTries((n) => n + 1), []) };
}

/** Plays a finished log back. `shown` is how many events have happened; null means no replay. */
export function useReplay(log: PPEvent[]) {
  const times = useMemo(() => replayTimes(log), [log]);
  const total = times.at(-1) ?? 0;
  const [time, setTime] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [scrubbed, setScrubbed] = useState(false);
  const head = useRef({ t: 0 });
  useEffect(() => () => { gsap.killTweensOf(head.current); }, []);

  const pause = () => { gsap.killTweensOf(head.current); setPlaying(false); };
  const play = () => {
    if (head.current.t >= total) head.current.t = 0;
    setScrubbed(false);
    setPlaying(true);
    setTime(head.current.t);
    gsap.to(head.current, {
      t: total, duration: (total - head.current.t) / 1000, ease: "none", overwrite: true,
      onUpdate: () => setTime(head.current.t), onComplete: () => setPlaying(false),
    });
  };
  const seek = (t: number) => { pause(); head.current.t = t; setScrubbed(true); setTime(t); };
  const close = () => { pause(); head.current.t = 0; setScrubbed(true); setTime(null); };
  return {
    time, total, playing, scrubbed, play, pause, seek, close,
    shown: time === null ? null : times.filter((t) => t <= time).length,
  };
}
