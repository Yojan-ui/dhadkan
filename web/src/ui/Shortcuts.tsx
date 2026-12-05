// Keyboard shortcuts: one listener, and the list shown by "?".
import { useEffect, useRef } from "react";
import type { Meta } from "../api";

type Drawer = "operator" | "eval" | "log";
export interface Keys {
  back: () => void;
  help: () => void;
  drawer: (d: Drawer) => void;
  cluster: () => void;
  shed: (i: number) => void;
  machine: (dir: 1 | -1) => void;
  step?: (n: number) => void;
  play?: () => void;
  live?: () => void;
  replay: () => void;
  connections?: () => void;
  tour?: () => void;
}

export const KEYS: [string, string][] = [
  ["?", "show these keys"],
  ["W", "how it works: a short walkthrough (Esc skips it)"],
  ["Esc", "close the right panel / back to the whole estate"],
  ["0", "whole estate"],
  ["1 2 3", "fly into shed A, B or C"],
  ["[ ]", "previous / next machine in the shed"],
  ["← →", "time machine: one reading back / forward"],
  ["Shift + ← →", "time machine: one day back / forward"],
  ["Space", "play / pause the 14 days"],
  ["N", "back to now (live)"],
  ["D", "demo replay on / off (restarts from empty)"],
  ["C", "connections: power, air, water and material links (simulated layout)"],
  ["O  E  L", "operator, evaluation, decision log"],
];

export function useShortcuts(k: Keys) {
  const ref = useRef(k);
  useEffect(() => {
    ref.current = k;
  });
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) {
        if (e.key === "Escape") t.blur(); // the slider and text fields keep their own keys
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const c = ref.current;
      const map: Record<string, (() => void) | undefined> = {
        "?": c.help,
        Escape: c.back,
        "0": c.cluster,
        "1": () => c.shed(0),
        "2": () => c.shed(1),
        "3": () => c.shed(2),
        "[": () => c.machine(-1),
        "]": () => c.machine(1),
        ArrowLeft: c.step && (() => c.step?.(e.shiftKey ? -3 : -1)),
        ArrowRight: c.step && (() => c.step?.(e.shiftKey ? 3 : 1)),
        " ": c.play,
        n: c.live,
        d: c.replay,
        c: c.connections,
        w: c.tour,
        o: () => c.drawer("operator"),
        e: () => c.drawer("eval"),
        l: () => c.drawer("log"),
      };
      const fn = map[e.key.length === 1 ? e.key.toLowerCase() : e.key] ?? map[e.key];
      if (!fn) return;
      e.preventDefault();
      fn();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
}

/** The "?" panel: how to read the scene, the keys, and what is assumed. */
export function Help({ meta, onTour }: { meta: Meta; onTour?: () => void }) {
  return (
    <div className="help">
      {onTour && (
        <div className="help-tour">
          <button className="btn" onClick={onTour}>
            How it works
          </button>
          <span className="small muted">
            eight short steps around the floor; it sends nothing and Skip puts everything back
          </span>
        </div>
      )}
      <h3>The scene</h3>
      <ul className="small">
        <li>
          <span className="ring-sw" /> A glowing ring under a machine fills clockwise toward its own alarm
          level: amber near it, orange at alarm or when it sounds like a fault confirmed in another shed. A
          healthy machine keeps a faint ring; grey means stopped or no signal.
        </li>
        <li>An orange outline, light and label mark a machine that needs a visit now.</li>
        <li>
          Shake = the anomaly score of the current second, clear only past the alarm level. Ripples =
          loudness. Speeds are assumed from the nameplate.
        </li>
        <li>Dashed orange arcs join a machine to the shed where the same fault was confirmed.</li>
        <li>The orange line on the road is the technician&rsquo;s route, stops numbered in order.</li>
        <li>
          Connections (C) draws the power, air, water and material links of the simulated layout; &ldquo;What
          if it stops?&rdquo; ripples amber along what would run out of work. Double click a machine to see
          inside it.
        </li>
      </ul>
      <h3>Keys</h3>
      <table className="kv">
        <tbody>
          {KEYS.map(([k, what]) => (
            <tr key={k}>
              <th>
                <kbd className="mono">{k}</kbd>
              </th>
              <td>{what}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>What is not real</h3>
      <ul className="small muted">
        <li>
          The estate is a schematic: sheds stand side by side here; travel times use their real distances.
        </li>
        <li>
          Belts and pulleys turn at assumed nameplate speeds (
          {Object.entries(meta.nominal_rpm ?? {})
            .map(([t, r]) => `${t} ${r} rpm`)
            .join(", ")}
          ), slowed down to be visible. {meta.rpm_note}
        </li>
        <li>
          Rupees use assumed costs (data/sim/costs.json). Growing faults are synthetic mixes of real
          recordings.
        </li>
      </ul>
    </div>
  );
}
