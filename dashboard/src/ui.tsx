import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { highlightLines, parseDiff, type Token } from "./code";
import type { ApiError } from "./api";

/** Keeps --x and --w on the container in step with its selected child, so one highlight can slide between them. */
export function useSlider(ref: RefObject<HTMLElement | null>, dep: unknown) {
  useLayoutEffect(() => {
    const host = ref.current!;
    const place = () => {
      const on = host.querySelector<HTMLElement>('[aria-checked="true"], [aria-current="page"]');
      host.style.setProperty("--x", `${on?.offsetLeft ?? 0}px`);
      host.style.setProperty("--w", `${on?.offsetWidth ?? 0}px`);
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(host);
    return () => watch.disconnect();
  }, [ref, dep]);
}

/** One choice out of a few. Arrow keys move, as in any radio group. */
export function Choice<T extends string | number>({ label, value, options, onChange }: {
  label: string; value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useSlider(ref, value);
  const move = (e: KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const i = options.findIndex((o) => o.value === value);
    const next = (i + step + options.length) % options.length;
    onChange(options[next].value);
    (ref.current!.children[next] as HTMLElement).focus();
  };
  return (
    <div className="choice" role="radiogroup" aria-label={label} ref={ref} onKeyDown={move}>
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={o.value === value}
          tabIndex={o.value === value ? 0 : -1} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

const Tokens = ({ tokens }: { tokens: Token[] }) =>
  tokens.map((t, i) => (t.kind === "plain" ? t.text : <span key={i} className={`t-${t.kind}`}>{t.text}</span>));

/** A block of Python with its real line numbers. `mark` shades a range of them. */
export function Code({ source, start = 1, mark, label }: { source: string; start?: number; mark?: [number, number]; label: string }) {
  return (
    <div className="code" tabIndex={0} role="region" aria-label={label}>
      <pre>
        {highlightLines(source.replace(/\n$/, "")).map((tokens, i) => {
          const n = start + i;
          return (
            <div key={n} className={mark && n >= mark[0] && n <= mark[1] ? "line is-marked" : "line"}>
              <span className="no" aria-hidden="true">{n}</span><code><Tokens tokens={tokens} />{"\n"}</code>
            </div>
          );
        })}
      </pre>
    </div>
  );
}

const SIGN = { add: "+", del: "−", same: " ", hunk: "" };

export function Diff({ diff, label }: { diff: string; label: string }) {
  const files = parseDiff(diff);
  if (!files.length) return <pre className="code plain">{diff || "The patch is empty."}</pre>;
  return files.map((f) => (
    <div key={f.path} className="diff">
      <p className="path">{f.path}</p>
      <div className="code" tabIndex={0} role="region" aria-label={`${label}, ${f.path}`}>
        <pre>
          {f.lines.map((l, i) => l.kind === "hunk" ? (
            <div key={i} className="line hunk"><code>{l.text}{"\n"}</code></div>
          ) : (
            <div key={i} className={`line ${l.kind}`}>
              <span className="no" aria-hidden="true">{l.old}</span><span className="no" aria-hidden="true">{l.new}</span>
              <span className="sign">{SIGN[l.kind]}</span><code><Tokens tokens={highlightLines(l.text)[0]} />{"\n"}</code>
            </div>
          ))}
        </pre>
      </div>
    </div>
  ));
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current!.showModal(); }, []);
  return (
    <dialog ref={ref} aria-label={title} onClose={onClose} onClick={(e) => { if (e.target === ref.current) ref.current.close(); }}>
      <div className="dialog-body">
        <header><h2>{title}</h2><button type="button" className="quiet" onClick={() => ref.current!.close()}>Close</button></header>
        {children}
      </div>
    </dialog>
  );
}

/** Width of an element, for charts drawn at real pixel size. */
export function useWidth(ref: RefObject<HTMLElement | null>) {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const watch = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    watch.observe(ref.current!);
    return () => watch.disconnect();
  }, [ref]);
  return width;
}

/** What stands in when a screen has nothing to show. */
export function Notice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="notice">
      <h2>{title}</h2>
      <div>{children}</div>
    </section>
  );
}

export function LoadError({ error, retry }: { error: ApiError; retry: () => void }) {
  return (
    <Notice title={error.status === 0 ? "The server is not answering" : "That did not load"}>
      <p>{error.message}{error.status === 0 && <> Start it with <code>patchproof serve</code>, then try again.</>}</p>
      <button type="button" className="button" onClick={retry}>Try again</button>
    </Notice>
  );
}
