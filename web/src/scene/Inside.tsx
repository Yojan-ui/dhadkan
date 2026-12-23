// "Look inside": the selected machine opened up on the floor screen itself. Its parts (the same pieces the
// floor draws, one mesh each) are coloured by what the diagnosis says, and turn and shake as on the floor;
// a slider pulls it apart. Beside it: the live spectrogram, what the diagnosis blames, what its stop would
// take with it (the simulated layout's cascade), and how far the repair loop has got. Parts and their
// health come from /api/machine/{id}/twin; nothing here measures a part.
import { lazy, Suspense, useEffect, useState } from "react";
import { get, type Alert, type Cascade, type Machine } from "../api";
import { inr, twinWords } from "../theme";
import { Spectro2D } from "../ui/bits";
import { TOP } from "./layout";
import type { TwinPart } from "../machine/MachineModel";

const MachineModel = lazy(() => import("../machine/MachineModel").then((x) => ({ default: x.MachineModel })));

interface TwinResp {
  machine: { nominal_rpm: number | null };
  label: "LIVE" | "DEMO";
  parts: TwinPart[];
  card_text: string | null;
}

/** How far this machine's case has got, from the alert log and the signed repair records only. */
export function repairSteps(m: Machine, alerts: Alert[]) {
  const mine = alerts.filter((a) => a.machine === m.id);
  const warned = mine.some((a) => a.kind !== "job" && ["sent", "dry_run", "queued"].includes(a.status));
  const yes = mine.some((a) => a.choice === "book");
  const job = Boolean(m.maintenance?.job_booked);
  const fixed = m.maintenance?.last_repair?.outcome ?? null;
  // the Haan button on this screen answers the alert too, also when no phone number was given
  const here = !warned && (yes || job);
  const heard = m.status === "alarm" || m.status === "early_match" || m.status === "watch" || warned || job;
  return [
    { label: "Heard it", done: heard, note: heard ? twinWords(m) : "sounds normal" },
    {
      label: here ? "Owner told" : "Owner told on WhatsApp",
      done: warned || here,
      note: warned ? "in their language" : here ? "on this screen" : "",
    },
    { label: here ? "Owner said yes" : "Owner said 1 (book)", done: yes || job, note: "" },
    { label: "Mechanic job sent", done: job, note: job ? "part reserved: MOCK dealer" : "" },
    {
      label: "Repair verified by sound",
      done: Boolean(fixed),
      note: fixed ? `${fixed} · khata entry (DEMO)` : "",
    },
  ];
}

export function Inside({
  m,
  alerts,
  cascade,
  names,
  reduced,
  onClose,
}: {
  m: Machine;
  alerts: Alert[];
  cascade: Cascade | null;
  names: Record<string, string>;
  reduced: boolean;
  onClose: () => void;
}) {
  const [twin, setTwin] = useState<TwinResp | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [explode, setExplode] = useState(0.25);
  useEffect(() => {
    let on = true;
    get<TwinResp>(`/api/machine/${m.id}/twin`)
      .then((t) => on && setTwin(t))
      .catch(() => on && setTwin(null));
    return () => {
      on = false;
    };
  }, [m.id, m.status, m.maintenance?.job_booked]);
  // the sound names the fault, not which of two like bearings has it: every part it can be is named
  const named = (twin?.parts ?? []).filter((p) => p.health === "fault").map((p) => p.name.en);
  const steps = repairSteps(m, alerts);
  const at = steps[0].done ? steps.findIndex((s) => !s.done) : -1; // nothing heard: no step is under way
  return (
    <section className="inside" aria-label={`${m.name}, inside`}>
      <header>
        <b>Inside {m.name}</b>
        <span className="muted small"> · {twinWords(m)}</span>
        {twin && <span className={`inside-tag ${twin.label.toLowerCase()}`}>{twin.label}</span>}
        <button className="btn inside-x" onClick={onClose} aria-label="close the inside view" title="Esc">
          ×
        </button>
      </header>
      <div className="inside-stage">
        {twin ? (
          <Suspense fallback={<div className="skel" />}>
            <MachineModel
              m={m}
              parts={twin.parts}
              rpm={twin.machine.nominal_rpm}
              explode={explode}
              hovered={hover}
              onHover={setHover}
              reduced={reduced}
              dist={3.4 * Math.max(1, TOP[m.shape] / 1.15)} // a tall machine from a little further back
            />
          </Suspense>
        ) : (
          <div className="skel" />
        )}
        <label className="inside-explode small mono">
          pull apart
          <input
            type="range"
            min={0}
            max={1}
            step={0.01}
            value={explode}
            onChange={(e) => setExplode(Number(e.target.value))}
            aria-label="pull the machine apart"
          />
        </label>
      </div>
      <div className="inside-side">
        <div className="inside-block">
          <h4>Live sound</h4>
          <Spectro2D m={m} height={64} />
        </div>
        <div className="inside-block">
          <h4>Diagnosis points at</h4>
          <p className={named.length ? "accent" : "muted"}>
            {named.length ? named.join(" or ") : (twin?.card_text ?? "no fault named: every part grey")}
          </p>
          <ul className="inside-parts small">
            {(twin?.parts ?? []).map((p) => (
              <li
                key={p.id}
                className={`ip-${p.health} ${hover === p.id ? "hot" : ""}`}
                onMouseEnter={() => setHover(p.id)}
                onMouseLeave={() => setHover(null)}
              >
                <i /> {p.name.en}
              </li>
            ))}
          </ul>
        </div>
        {cascade && (
          <div className="inside-block">
            <h4>If it stops</h4>
            <p className="small">
              {cascade.covered_by.length
                ? `${cascade.covered_by.map((id) => names[id] ?? id).join(", ")} takes over: nothing else stops.`
                : cascade.stops.length
                  ? `${cascade.stops.map((id) => names[id] ?? id).join(", ")} stop${cascade.stops.length > 1 ? "" : "s"} too.`
                  : "No other machine stops, but the line's output does."}
            </p>
            <p className="mono small">
              <span className="accent">{inr(cascade.total_inr)}</span> for {cascade.downtime_h} h down
            </p>
            <p className="muted tiny">{cascade.label}</p>
          </div>
        )}
        <div className="inside-block">
          <h4>Repair loop</h4>
          <ol className="inside-steps small">
            {steps.map((s, i) => (
              <li key={s.label} className={s.done ? "done" : i === at ? "now" : ""}>
                <i />
                <span>
                  {s.label}
                  {s.note && <small className="muted"> · {s.note}</small>}
                </span>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}
