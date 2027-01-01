import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, useLoad } from "../api";
import { Mark } from "../marks";
import { ScrollTrigger, gsap, reducedMotion, useGSAP } from "../motion";
import type { ShopScene } from "../shop/scene";
import { CHECKS } from "../view";
import type { CheckId } from "../types";
import { Code } from "../ui";
import { AcceptedChart } from "./accepted";

const STOPS = ["Start", "Running", "Failure", "The line", "Testing", "Approval"];
const HELD: Record<CheckId, string> = {
  integrity: "No test was weakened", reproduction: "The bug is reproduced, then gone", existing_tests: "Existing tests pass",
  replay: "Recorded traffic gets the same answers", business_rules: "No order is charged twice",
  performance: "Speed stays within limits", mutation: "The tests notice broken code",
};
const PIPELINE: [string, string, string][] = [
  ["Detector", "Watches error rate, latency, memory and business rules.", "One incident, with its evidence"],
  ["Diagnoser", "Reads traces, logs and recent commits.", "Suspect files and lines, with reasons"],
  ["Reproducer", "Writes a test for the failure.", "A test that fails every time"],
  ["Patcher", "Proposes a small diff in a sandbox with no network and no secrets.", "An unproven patch"],
  ["Gate", "Tries to reject the patch, seven ways.", "Seven passed checks, or a refusal"],
  ["Human", "Reads the proof and decides. The agent cannot merge or deploy.", "A merged fix"],
];

function Story() {
  const root = useRef<HTMLElement>(null), canvas = useRef<HTMLCanvasElement>(null), labels = useRef<HTMLDivElement>(null);
  const shop = useRef<ShopScene>(null), record = useRef<HTMLDivElement>(null);
  const [step, setStep] = useState(0);
  const [approved, setApproved] = useState(false);
  const [ready, setReady] = useState(false);
  const stride = () => (root.current!.offsetHeight - innerHeight) / (STOPS.length - 1);

  useEffect(() => {
    const place = () => Math.min(STOPS.length - 1, Math.max(0, (scrollY - root.current!.offsetTop) / stride()));
    const onScroll = () => setStep(Math.round(place()));
    onScroll();
    addEventListener("scroll", onScroll, { passive: true });
    let gone = false;
    // Without WebGL the words still tell the whole story on a plain sky
    import("../shop/scene").then(({ createShop }) => {
      if (!gone) shop.current = createShop(canvas.current!, labels.current!, place, () => setReady(true));
    }).catch((e) => console.warn("The 3D shop could not start:", e));
    return () => { gone = true; removeEventListener("scroll", onScroll); shop.current?.dispose(); shop.current = null; };
  }, []);
  // Scrolling back replays the story
  useEffect(() => { if (step < 5) setApproved(false); }, [step]);
  useEffect(() => {
    shop.current?.setLive(approved);
    if (approved) record.current!.focus({ preventScroll: true });
  }, [approved]);

  const go = (i: number) => scrollTo({ top: root.current!.offsetTop + i * stride(), behavior: reducedMotion() ? "auto" : "smooth" });
  const stop = (i: number) => ({ className: `stop${step === i ? " is-on" : ""}${i > 2 ? " is-beside" : ""}`, inert: step !== i });
  const failing = (step === 2 || step === 4) && <em>charging twice</em>;

  return (
    <section className="story" ref={root} aria-label="How a fix is proven">
      <div className={`stage${ready ? " is-ready" : ""}${step > 2 ? " is-beside" : ""}`}>
        <canvas ref={canvas} aria-hidden="true" />
        <div className="tags" ref={labels} aria-hidden="true">
          <span data-at="orders">orders</span><span data-at="catalog">catalog</span><span data-at="inventory">inventory</span>
          <span data-at="payments">payments {failing}</span><span data-at="provider">provider</span><span data-at="twin" className="good">payments, patched</span>
        </div>
        <div {...stop(0)}>
          <h1>Every fix is proven before you see it.</h1>
          <p>PatchProof finds a failure in a running backend, patches the code, and tests the patch against recorded traffic.</p>
          <div className="acts"><button type="button" className="button is-main" onClick={() => go(1)}>Watch it happen</button>
            <Link className="button" to="/incidents" viewTransition>Open the incidents</Link></div>
        </div>
        <div {...stop(1)}><h2>This is a shop, running.</h2><p>Five services pass requests to each other. Every stack is a source file, as tall as the file is long.</p></div>
        <div {...stop(2)}><h2>A retry charges a customer twice.</h2><p>Payments starts breaking a business rule. PatchProof opens an incident and collects the evidence.</p></div>
        <div {...stop(3)}>
          <h2>It finds the line.</h2><p>Each retry made a new key, so the provider saw a new payment. The fix reuses the payment’s own key.</p>
          <div className="line-fix"><p className="path">payments/charges.py</p>
            <Code label="The repaired call" start={33} mark={[34, 34]} source={"accepted = await provider.charge(\n    charge_key(payment[\"id\"]),\n    f\"order-{order_id}\", amount_cents, card_token,\n)"} />
            <p className="was">Before: <del>uuid4().hex</del></p></div>
        </div>
        <div {...stop(4)}>
          <h2>Old and new get the same requests.</h2><p>Seven checks try to reject the patch. One failure is enough.</p>
          <ol className="held">{CHECKS.map((c, i) => <li key={c} style={{ "--i": i } as React.CSSProperties}><Mark id={c} size={26} />{HELD[c]}</li>)}</ol>
        </div>
        <div {...stop(5)}>
          <div className={`ask${approved ? " is-gone" : ""}`} inert={approved}>
            <h2>You decide what goes live.</h2><p>The agent cannot merge or deploy. It waits for a person.</p>
            <div className="acts"><button type="button" className="button is-main" onClick={() => setApproved(true)}>Approve the fix</button></div>
          </div>
          <div className={`done${approved ? " is-on" : ""}`} inert={!approved} ref={record} tabIndex={-1}>
            <h2>The fix goes live.</h2><p>The patched service takes the old one’s place, and the held requests go through.</p>
            <dl><div><dt>Incident</dt><dd>Example run</dd></div><div><dt>Checks passed</dt><dd>7 of 7</dd></div><div><dt>Approved by</dt><dd>You</dd></div></dl>
          </div>
        </div>
        <nav className="stops" aria-label="Story">{STOPS.map((name, i) => <button key={name} type="button" aria-current={step === i ? "step" : undefined} onClick={() => go(i)}>{name}</button>)}</nav>
      </div>
    </section>
  );
}

export function Component() {
  const sheet = useRef<HTMLDivElement>(null);
  const { data, error } = useLoad(api.benchmark);
  useEffect(() => { document.title = "PatchProof: fixes that have to prove themselves"; }, []);
  useGSAP(() => {
    if (reducedMotion()) return;
    gsap.utils.toArray<HTMLElement>("[data-rise]").forEach((el) => {
      gsap.from(el.children, { opacity: 0, y: 36, stagger: 0.07, duration: 0.9, scrollTrigger: { trigger: el, start: "top 82%", once: true } });
    });
  }, { scope: sheet });
  // The numbers arrive late, so triggers below them need new positions
  useEffect(() => { ScrollTrigger.refresh(); }, [data, error]);

  return (
    <main id="main" className="landing">
      <Story />
      <div className="sheet" ref={sheet}>
        <section className="problem" data-rise>
          <h2>A plausible patch can pass every test and still be wrong.</h2>
          <div><p>It can hide the symptom, break something nobody was looking at, or fit one test and nothing else. A model writes such a patch in seconds, and it reads well.</p>
            <p>So PatchProof trusts no patch, its own included, until the evidence is in.</p></div>
        </section>
        <section className="pipeline"><h2>From failure to proof</h2>
          <ol data-rise>{PIPELINE.map(([name, job, out]) => <li key={name}><h3>{name}</h3><p>{job}</p><p className="out">{out}</p></li>)}</ol>
          <p className="aside">When the gate refuses a patch, the reasons go back to the patcher for another attempt, up to a fixed number of times. After that, the incident goes to a person.</p>
        </section>
        <section className="answer"><h2>How many accepted fixes are wrong?</h2>
          {data ? <>{data.notes.length > 0 && <p className="aside">{data.notes[0]}</p>}<AcceptedChart data={data} /><p><Link to="/benchmark" viewTransition>See every bug, check and attack</Link></p></>
            : error?.status === 404 ? <p className="unmeasured">Not measured yet. The numbers appear here once the benchmark has run.</p>
            : error ? <p className="unmeasured">The results could not be loaded: {error.message}</p>
            : <div className="skeleton tall" />}
        </section>
        <section className="close" data-rise><h2>See a real run.</h2><Link className="button is-main" to="/incidents" viewTransition>Open the incidents</Link></section>
      </div>
    </main>
  );
}
