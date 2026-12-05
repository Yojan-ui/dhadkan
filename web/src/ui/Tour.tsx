// "How it works": a walkthrough card that moves the camera through the floor, one step at a time.
// It only changes what is shown (camera view, Connections, a cascade). It never sends a WhatsApp and never
// starts Demo mode by itself: starting it clears the live floor, so the card offers it as a button, and only
// when the WhatsApp provider is the dry run. Skip puts the view back exactly as it was.
import { useEffect, useMemo, useRef, useState } from "react";
import { post, type Meta, type State } from "../api";
import { inr } from "../theme";
import { RepairLoop } from "./RepairLoop";
import { lastAlert, tourMachine, tourSteps, type TourStep } from "./tourSteps";

export function Tour({
  state,
  meta,
  onStep,
  onEnd,
}: {
  state: State;
  meta: Meta;
  onStep: (s: TourStep) => void;
  /** finished: true ends on the whole view; false (skip) restores what was there */
  onEnd: (finished: boolean) => void;
}) {
  const [i, setI] = useState(0);
  const steps = useMemo(() => tourSteps(state, meta), [state, meta]);
  const step = steps[Math.min(i, steps.length - 1)];
  const key = step?.key;
  const apply = useRef(onStep);
  useEffect(() => {
    apply.current = onStep;
  });
  // move the camera when the step changes (not on every state update)
  useEffect(() => {
    const s = steps.find((x) => x.key === key);
    if (s) apply.current(s);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const last = i >= steps.length - 1;
  const next = () => (last ? onEnd(true) : setI(i + 1));
  const back = () => setI(Math.max(0, i - 1));
  const nav = useRef({ next, back, skip: () => onEnd(false) });
  useEffect(() => {
    nav.current = { next, back, skip: () => onEnd(false) };
  });
  // the tour's own keys win over the app's shortcuts while it is open
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const f =
        e.key === "Escape"
          ? nav.current.skip
          : e.key === "ArrowRight" || e.key === "Enter"
            ? nav.current.next
            : e.key === "ArrowLeft"
              ? nav.current.back
              : null;
      if (!f) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      f();
    };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, []);
  if (!step) return null;
  const m = tourMachine(state);
  const sent = m ? lastAlert(state.alerts, m.id) : undefined;
  const dry = state.whatsapp.provider === "dry_run";
  return (
    <aside className="tour" role="dialog" aria-label="How it works">
      <div className="row between small muted">
        <span>
          How it works · {i + 1} / {steps.length}
        </span>
        <button className="btn ghost tour-skip" onClick={() => onEnd(false)} title="Esc">
          Skip
        </button>
      </div>
      <h3>{step.title}</h3>
      <p>{step.body}</p>
      {step.hi && (
        <p className="tour-hi" lang="hi">
          {step.hi}
        </p>
      )}
      {step.rupees && (
        <div className="tour-inr">
          {step.rupees.map((r) => (
            <div key={r.label}>
              <span className="mono accent">{inr(r.inr)}</span> <span className="small">{r.label}</span>
            </div>
          ))}
          {step.hours !== undefined && (
            <div>
              <span className="mono">{step.hours} h</span> <span className="small">of downtime avoided</span>
            </div>
          )}
          {step.basis && <div className="small muted">{step.basis}</div>}
        </div>
      )}
      {step.show === "bubble" && sent && (
        <div className="tour-phone" aria-label="WhatsApp message">
          <div className="tour-bubble" lang={sent.lang}>
            {sent.body}
          </div>
          <div className="small muted">
            {sent.status === "dry_run" ? "DRY RUN · not sent" : sent.status} · already in the alert log
          </div>
        </div>
      )}
      {step.show === "loop" && m && (
        <RepairLoop m={m} alerts={state.alerts} messages={state.messages} tick={state.tick} />
      )}
      {step.show === "demo" && (
        <div className="tour-demo small">
          {dry ? (
            <>
              Demo mode is off. Starting it clears the live floor and replays the failure from the start; the
              WhatsApp provider is the dry run, so nothing is sent.{" "}
              <button className="btn ghost" onClick={() => post("/api/demo", { on: true })}>
                Start Demo mode
              </button>
            </>
          ) : (
            <>
              Demo mode is off, and WhatsApp here sends for real, so the tour will not start it. Use the Demo
              mode button in the header to start it with a judge&rsquo;s number.
            </>
          )}
        </div>
      )}
      <div className="row between">
        <button className="btn ghost" onClick={back} disabled={i === 0}>
          Back
        </button>
        <button className="btn" onClick={next}>
          {last ? "Done" : "Next"}
        </button>
      </div>
    </aside>
  );
}
