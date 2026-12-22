// "How it works": a short guided walk through the twin. Each step flies the camera somewhere, may switch the
// connections view on, and says in two sentences what is happening and why it helps the owner. It never
// sends a message or changes anything on the server; "Start the demo" only does what the Demo button does.
// Skip (or Esc) puts the view back where it was.
import { useEffect } from "react";
import type { Machine, Meta } from "../api";
import type { View } from "./CameraRig";

export interface TourStep {
  title: string;
  body: string;
  hi?: string;
  view: (ctx: Ctx) => View;
  connections?: boolean;
  /** the machine whose links and cascade are lit */
  focus?: (ctx: Ctx) => string | null;
  demo?: boolean;
}
export interface Ctx {
  meta: Meta;
  machines: Machine[];
}

const faultM = ({ meta, machines }: Ctx) =>
  machines.find((m) => m.status === "alarm" || m.status === "early_match")?.id ??
  machines.find((m) => m.id === meta.fault_machine)?.id ??
  machines[0]?.id ??
  null;
const millFeeder = ({ machines }: Ctx) =>
  machines.find((m) => m.id === "C-F1")?.id ?? machines[0]?.id ?? null;

export const STEPS: TourStep[] = [
  {
    title: "Three small factories, live",
    body: "A weaving shed, a pump workshop and a flour mill near Pune. The layout and the owners are a demo; every machine plays real recorded machine sound from public lab datasets (MIMII, DCASE, NASA IMS, CWRU).",
    hi: "तीन छोटी फैक्ट्रियाँ — लेआउट डेमो है, मशीनों की आवाज़ असली रिकॉर्डिंग है।",
    view: () => ({ kind: "cluster" }),
  },
  {
    title: "A cheap sensor on every machine",
    body: "A small microphone/vibration node sits on each machine (its green light stays on while readings arrive). The shed's gateway sends 10 s of sound at a time, and keeps it in an outbox if the network drops.",
    view: ({ meta }) => ({ kind: "shed", factory: meta.factories[0]?.id ?? "A" }),
  },
  {
    title: "Each machine learns its own normal",
    body: "No fault recordings are needed: a small model learns what this machine sounds like when it is healthy, and scores every new reading against its own alarm level. The ring under each machine fills as it gets closer.",
    view: (c) => ({ kind: "machine", id: faultM(c) ?? "A-P1" }),
  },
  {
    title: "Something changes",
    body: "When the score climbs, the machine shakes harder here, its ring turns amber then orange, and the diagnosis names the part (for example a worn motor bearing). Start the demo to watch a real recorded fault develop.",
    view: (c) => ({ kind: "machine", id: faultM(c) ?? "A-P1", close: true }),
    demo: true,
  },
  {
    title: "Machines depend on each other",
    body: "Power, air, water and product link the machines. If the blower that lifts grain stops, the mill starves and bagging stops too: the orange lines show how far one stop travels, and what that costs.",
    view: () => ({ kind: "shed", factory: "C" }),
    connections: true,
    focus: millFeeder,
  },
  {
    title: "The owner gets a WhatsApp",
    body: "Dhadkan writes to the owner in their own language with what is wrong, how long they have and what it costs to wait. They reply 1 to book a visit; nothing is booked or bought without that reply.",
    view: (c) => ({ kind: "machine", id: faultM(c) ?? "A-P1" }),
    focus: faultM,
  },
  {
    title: "The repair loop runs itself",
    body: "On the owner's 1, the mechanic gets the job with the fault and part number, the dealer reserves the part (MOCK), the van follows the planned route, and a fresh recording after the repair proves it is fixed before the khata entry is made.",
    view: () => ({ kind: "cluster" }),
  },
  {
    title: "Why this helps",
    body: "A planned repair costs hours; a breakdown costs days of output, idle wages and rush prices for parts. Dhadkan listens all day so nobody has to, and turns a sound into a booked, verified repair.",
    view: () => ({ kind: "cluster" }),
  },
];

export function Tour({
  step,
  demoOn,
  onStep,
  onDemo,
  onEnd,
}: {
  step: number;
  demoOn: boolean;
  onStep: (i: number) => void;
  onDemo: () => void;
  onEnd: () => void;
}) {
  const s = STEPS[step];
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") onStep(Math.min(STEPS.length - 1, step + 1));
      if (e.key === "ArrowLeft") onStep(Math.max(0, step - 1));
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [step, onStep]);
  if (!s) return null;
  return (
    <aside className="tour" role="dialog" aria-label="How it works">
      <div className="tour-dots" aria-hidden>
        {STEPS.map((_, i) => (
          <i key={i} className={i === step ? "on" : i < step ? "past" : ""} />
        ))}
      </div>
      <p className="tour-n mono small">
        How it works · {step + 1} / {STEPS.length}
      </p>
      <h3>{s.title}</h3>
      <p>{s.body}</p>
      {s.hi && (
        <p className="muted small" lang="hi">
          {s.hi}
        </p>
      )}
      <div className="tour-btns">
        <button className="btn" onClick={onEnd}>
          {step === STEPS.length - 1 ? "Done" : "Skip"}
        </button>
        {s.demo && !demoOn && (
          <button className="btn" onClick={onDemo} title="the same as the Demo button (D)">
            Start the demo
          </button>
        )}
        <span className="grow" />
        <button className="btn" disabled={step === 0} onClick={() => onStep(step - 1)}>
          Back
        </button>
        {step < STEPS.length - 1 && (
          <button className="btn yes" onClick={() => onStep(step + 1)}>
            Next
          </button>
        )}
      </div>
    </aside>
  );
}
