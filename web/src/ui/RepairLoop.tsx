// The repair loop for one machine, step by step, from what the backend has recorded:
//   Alert sent -> Owner said 1 -> Mechanic booked -> Part reserved (MOCK dealer) -> Repaired
//   -> Verified by a new recording -> Khata entry
// Sources: the alert log (state.alerts), the owner's reply, machine.maintenance (jobs and signed repair
// records) and the repair module's case (/api/repair-loop/cases: steps, MOCK orders, khata rows). A done
// step is filled, the next one pulses, and the steps that are simulated in this demo say so.
import { useEffect, useState } from "react";
import { get, type Alert, type Machine, type Message } from "../api";
import { loopSteps, type CaseRow, type Timeline } from "./loop";

export function RepairLoop({
  m,
  alerts,
  messages,
  tick,
}: {
  m: Machine;
  alerts: Alert[];
  messages: Message[];
  tick: number;
}) {
  const [tl, setTl] = useState<Timeline | null>(null);
  useEffect(() => {
    let on = true;
    get<CaseRow[]>("/api/repair-loop/cases")
      .then((cs) => {
        const c = [...cs].reverse().find((x) => x.machine === m.id);
        return c ? get<Timeline>(`/api/repair-loop/cases/${encodeURIComponent(c.id)}`) : null;
      })
      .then((t) => on && setTl(t))
      .catch(() => on && setTl(null));
    return () => {
      on = false;
    };
  }, [m.id, tick]);
  const steps = loopSteps(m, alerts, messages, tl);
  const next = steps.findIndex((s) => !s.done);
  return (
    <ol className="loop" aria-label="repair loop">
      {steps.map((s, i) => (
        <li key={s.key} className={`loop-step ${s.done ? "done" : i === next ? "now" : ""}`}>
          <span className="loop-dot" aria-hidden />
          <span className="loop-label">{s.label}</span>
          {s.note && <span className="loop-note mono">{s.note}</span>}
        </li>
      ))}
    </ol>
  );
}
