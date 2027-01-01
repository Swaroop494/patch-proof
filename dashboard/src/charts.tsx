import { useRef, useState, type PointerEvent } from "react";
import { num } from "./format";
import type { Series, Signal, Span } from "./types";
import { useWidth } from "./ui";

/** Round axis steps that cover 0 to `max`. */
function ticks(max: number) {
  const raw = max / 3;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((s) => s * power).find((s) => s >= raw)!;
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => +(i * step).toPrecision(6));
}

export function SeriesChart({ series }: { series: Series }) {
  const host = useRef<HTMLDivElement>(null);
  const width = useWidth(host);
  const [at, setAt] = useState<number | null>(null);
  const { points, limit, unit, name } = series;
  const H = 150, left = 44, right = 14, top = 14, bottom = 24;
  const scale = ticks(Math.max(limit ?? 0, ...points.map((p) => p[1]), 1e-9) * 1.02);
  const t0 = points[0]?.[0] ?? 0, t1 = points.at(-1)?.[0] ?? 1;
  const x = (t: number) => left + ((t - t0) / (t1 - t0 || 1)) * (width - left - right);
  const y = (v: number) => H - bottom - (v / scale.at(-1)!) * (H - top - bottom);
  const nearest = (e: PointerEvent<SVGSVGElement>) => {
    const t = t0 + ((e.clientX - e.currentTarget.getBoundingClientRect().left - left) / (width - left - right)) * (t1 - t0);
    setAt(points.reduce((best, p, i) => (Math.abs(p[0] - t) < Math.abs(points[best][0] - t) ? i : best), 0));
  };
  const shown = at === null ? undefined : points[at];
  const peak = Math.max(...points.map((p) => p[1]));
  return (
    <figure className="chart">
      <figcaption>{name} <span>{unit}</span></figcaption>
      <div ref={host} className="chart-plot">
        {width > 0 && points.length > 1 && (
          <svg width={width} height={H} onPointerMove={nearest} onPointerLeave={() => setAt(null)} role="img"
            aria-label={`${name}: peaks at ${num(peak)} ${unit}${limit === null ? "" : `, limit ${num(limit)} ${unit}`}`}>
            {scale.map((v) => (
              <g key={v}><line className="grid" x1={left} x2={width - right} y1={y(v)} y2={y(v)} />
                <text x={left - 8} y={y(v) + 4} textAnchor="end">{num(v)}</text></g>
            ))}
            {[t0, t1].map((t, i) => <text key={i} x={x(t)} y={H - 6} textAnchor={i ? "end" : "start"}>{num(t)} s</text>)}
            {limit !== null && (
              <g><line className="limit" x1={left} x2={width - right} y1={y(limit)} y2={y(limit)} />
                <text className="limit-name" x={left + 6} y={y(limit) - 5}>Limit {num(limit)}</text></g>
            )}
            <polyline className="series" points={points.map((p) => `${x(p[0])},${y(p[1])}`).join(" ")} />
            {shown && (
              <g><line className="cross" x1={x(shown[0])} x2={x(shown[0])} y1={top} y2={H - bottom} />
                <circle className={limit !== null && shown[1] > limit ? "dot over" : "dot"} cx={x(shown[0])} cy={y(shown[1])} r="5" /></g>
            )}
          </svg>
        )}
        {shown && (
          <p className="tip" style={{ left: Math.min(Math.max(x(shown[0]), 70), width - 70) }}>
            <b>{num(shown[1])} {unit}</b> at {num(shown[0])} s
          </p>
        )}
      </div>
    </figure>
  );
}

/** Each signal against its own limit: the tick is the limit, the bar is what was measured. */
export function Signals({ signals }: { signals: Signal[] }) {
  return (
    <ul className="signals">
      {signals.map((s, i) => {
        const full = Math.max(s.value, s.limit, 1e-9) * 1.08;
        const over = s.value > s.limit;
        return (
          <li key={i} className={over ? "is-over" : ""}>
            <span className="signal-name">{s.label}</span>
            <span className="signal-bar" aria-hidden="true">
              <i style={{ width: `${Math.max(0, (100 * s.value) / full)}%` }} /><b style={{ left: `${Math.max(0, (100 * s.limit) / full)}%` }} />
            </span>
            <span className="signal-value"><strong>{num(s.value)} {s.unit}</strong> limit {num(s.limit)}</span>
          </li>
        );
      })}
    </ul>
  );
}

interface Row { span: Span; depth: number }
function tree(spans: Span[]): Row[] {
  const ids = new Set(spans.map((s) => s.span_id));
  const rows: Row[] = [];
  const seen = new Set<string>();
  const walk = (span: Span, depth: number) => {
    if (seen.has(span.span_id)) return;
    seen.add(span.span_id);
    rows.push({ span, depth });
    spans.filter((s) => s.parent_id === span.span_id).forEach((s) => walk(s, depth + 1));
  };
  spans.filter((s) => !s.parent_id || !ids.has(s.parent_id)).forEach((s) => walk(s, 0));
  spans.forEach((s) => walk(s, 0)); // a parent cycle has no root; still show its spans
  return rows;
}
const spanFailed = (s: Span) => (typeof s.status === "number" ? s.status >= 500 : /error/i.test(s.status) || +s.status >= 500);

export function Trace({ spans }: { spans: Span[] }) {
  const traces = Map.groupBy(spans, (s) => s.trace_id);
  return [...traces].map(([id, all]) => {
    const longest = Math.max(...all.map((s) => s.duration_ms), 1);
    return (
      <div key={id} className="trace">
        <p className="trace-id">Trace <code>{id}</code></p>
        <ol>
          {tree(all).map(({ span, depth }) => (
            <li key={span.span_id} className={spanFailed(span) ? "is-bad" : ""}>
              <span className="span-name" style={{ paddingLeft: Math.min(depth, 6) * 14 }}><b>{span.service}</b> {span.route || span.name}</span>
              <span className="span-bar" aria-hidden="true"><i style={{ width: `${Math.max(0.6, (100 * span.duration_ms) / longest)}%` }} /></span>
              <span className="span-time">{num(span.duration_ms)} ms</span>
              <span className="span-note">{spanFailed(span) ? `status ${span.status}` : ""}{typeof span.attrs?.db_queries === "number" ? ` ${span.attrs.db_queries} queries` : ""}</span>
            </li>
          ))}
        </ol>
      </div>
    );
  });
}
