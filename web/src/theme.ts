// Colours, and the few rules that turn a reading into words a mechanic would use.
import { useEffect, useState } from "react";
import type { Factory, Leg, Machine, Message, Route } from "./api";

export const C = {
  bg: "#000000",
  ground: "#1c1d20",
  slab: "#25272b",
  wall: "#2f3237",
  partA: "#4b4f56",
  partB: "#5d626a",
  partC: "#3b3e44",
  ink: "#ffffff",
  muted: "#8a8a8a",
  rule: "#1a1a1a",
  track: "#3d4046",
  grey: "#7d8189",
  amber: "#FE5101",
  accent: "#FE5101",
};

/** How close a machine is to its own alarm level, 0..1 (the ring's fill). */
export function fill(m: Machine) {
  const r = m.risk3 ?? m.latest?.risk ?? 0;
  return Math.max(0, Math.min(1, r));
}

/** The list ring's fill: how far it has learned while learning (its score means nothing yet), otherwise how
 * close it is to its own alarm level. */
export function ringFill(m: Machine) {
  if (twinState(m) === "learning")
    return m.learning ? Math.min(1, m.learning.day / Math.max(1, m.learning.of)) : 0;
  return fill(m);
}
/** The list ring's colour: the same state colours as the 3D rings and the legend (a learning machine near its
 * provisional level stays sand, it does not turn orange). */
export function ringCSS(m: Machine) {
  return TWIN_HEX[twinState(m)];
}

const FAULT_EN: Record<string, string> = {
  bearing: "bearing",
  imbalance: "imbalance",
  loose_belt: "loose belt",
  clog: "clogging",
};

/** A score against the machine's own alarm level, short: "0.84×", "2.61×", far past it "29×" (a failing
 * bearing reaches 30-40× and "2861%" told nobody anything). */
export function timesAlarm(r: number) {
  return r >= 10 ? `${Math.round(r)}×` : `${r.toFixed(2)}×`;
}

/** One line, the way the mechanic would say it. */
export function mechanicLine(m: Machine, factories: Factory[]) {
  if (!m.latest) return "No reading yet.";
  const pct = Math.round((m.risk3 ?? 0) * 100);
  const rising = m.days_rising > 1 ? ` Getting worse for ${m.days_rising} days.` : "";
  const fault = m.known_fault ? (FAULT_EN[m.known_fault] ?? m.known_fault) : null;
  switch (m.status) {
    case "alarm":
      return `Past its alarm level (${timesAlarm(m.risk3 ?? 0)} alarm). ${fault ? `Sounds like ${fault} trouble. ` : ""}Get it checked.${rising}`;
    case "early_match": {
      const area =
        m.registry?.from_area ?? factories.find((f) => f.id !== m.factory)?.area ?? "another factory";
      return `No alarm yet (${pct}%), but it sounds like the ${fault ?? "fault"} confirmed in ${area}. Have it looked at.`;
    }
    case "watch":
      return `Close to its alarm level (${pct}%). Keep an ear on it.${rising}`;
    case "learning": // its alarm level is still being learned: a score against it means nothing yet
      return m.learning
        ? `Learning what its normal sounds like: day ${m.learning.day} of ${m.learning.of}. No alarms until then.`
        : "Learning what its normal sounds like. No alarms until then.";
    default:
      return pct < 85
        ? `Sounds like its normal self (${pct}% of alarm).`
        : `A little off its usual sound (${pct}% of alarm). Nothing to do yet.${rising}`;
  }
}

/** Risk (score / own alarm level) as "81%". */
export function pct(r: number | null | undefined) {
  return r == null ? "--" : `${Math.round(r * 100)}%`;
}

export const STATUS_WORD: Record<string, string> = {
  ok: "normal",
  watch: "watch",
  alarm: "alert",
  early_match: "early match",
  no_data: "no reading yet",
  learning: "learning",
};

export const SHAPE_WORD: Record<string, string> = {
  pump: "pump",
  motor: "motor + blower",
  loom: "loom",
  mill: "flour mill",
};

/** Demo mode's bearing: a real NASA recording played as this machine's motor bearing. */
export const isBearingRun = (m: Machine) => m.source.startsWith("ims/");

export function sourceWord(m: Machine) {
  const [t, u] = m.source.split("/");
  if (isBearingRun(m)) return `NASA IMS test 2, bearing 1 (played as ${m.name}'s motor bearing)`;
  if (t === "gearbox")
    return `MIMII DUE gearbox ${u.replace("section_", "section ")} (stands in for the ${SHAPE_WORD[m.shape]}'s gear drive)`;
  return `MIMII ${t} ${u.replace("_", " ")}`;
}

export function fmtClock(iso: string | null | undefined, withDay = true) {
  if (!iso) return "--";
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short" });
  const t = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  return withDay ? `${day} ${t}` : t;
}

/** A day range in words: "0.2–4.8 d", ">6 d", or "today" once its far end is within half a day. */
export function dayRange(low: number | null | undefined, high: number | null | undefined, unit = " d") {
  if (low == null) return "";
  if (high == null) return `>${low}${unit}`;
  return high <= 0.5 ? "today" : `${low}–${high}${unit}`;
}

/** The owner's answer to the latest visit request for this machine; null when nobody was asked. */
export function answerFor(messages: Pick<Message, "machine" | "approved">[], machine: string) {
  const m = messages.filter((x) => x.machine === machine).at(-1);
  return m ? (m.approved === null ? "asked" : m.approved ? "yes" : "no") : null;
}

/** The one visit the top bar names, in words; null: no visit planned. A visit nobody has said yes to is a question,
 * never a "missed" visit: Demo mode's clock runs a day in seconds, so its time goes by before anyone can answer. */
export function topVisit(
  route: Route | null,
  messages: Pick<Message, "machine" | "approved" | "ts">[],
  machines: Pick<Machine, "id" | "status" | "maintenance">[],
): { machine: string; factory: string; words: string } | null {
  if (!route) return null;
  const said = (l: Leg) => answerFor(messages, l.machine);
  const wrong = (l: Leg) =>
    ["alarm", "early_match", "watch"].includes(machines.find((m) => m.id === l.machine)?.status ?? "");
  const repaired = (l: Leg) => {
    const at = machines.find((m) => m.id === l.machine)?.maintenance?.last_repair?.at;
    const ask = messages.filter((x) => x.machine === l.machine).at(-1);
    return !!at && !!ask && at >= ask.ts; // both on the plant's clock: that visit has been made
  };
  const legs = route.legs.filter((l) => !repaired(l));
  const leg =
    legs.find((l) => !l.passed && said(l) !== "no") ??
    legs.find((l) => said(l) === "asked") ??
    legs.find((l) => said(l) === "yes" && wrong(l)); // booked, and the machine still needs it
  if (!leg) return null;
  const now = said(leg);
  const word =
    now === "asked"
      ? "waiting for the owner's yes"
      : now === "yes"
        ? "visit booked"
        : `${route.technician.split(" ")[0]}'s next stop`;
  return {
    machine: leg.machine,
    factory: leg.factory,
    words: leg.passed || now === "asked" ? word : `${word} · ${fmtClock(leg.arrive)}`,
  };
}

export function fmtT(s: number | null | undefined) {
  if (s == null) return "0:00";
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

/** Rupees with Indian digit grouping: 93310 -> "₹93,310". */
export function inr(v: number) {
  return `₹${Math.round(v).toLocaleString("en-IN")}`;
}

export function useMedia(q: string) {
  const [v, setV] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const f = () => setV(mq.matches);
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, [q]);
  return v;
}
export const useReducedMotion = () => useMedia("(prefers-reduced-motion: reduce)");
/** A phone, upright or held sideways (wide but low). styles.css and App.tsx's 3D preload go by the same line. */
export const PHONE = "(max-width: 767px), (max-width: 960px) and (max-height: 480px)";
export const usePhone = () => useMedia(PHONE);
/** Fingers, not a mouse: phones and tablets get touch hints and bigger targets. */
export const useTouch = () => useMedia("(pointer: coarse)");

/** The digital twin's visual state, from the backend's status and operating state only. */
export type Twin = "normal" | "watch" | "alert" | "offline" | "learning";
export const TWIN_HEX: Record<Twin, string> = {
  normal: "#3E9E6A", // subtle green
  watch: "#E3A23B", // amber
  alert: "#FE5101", // signal orange: needs attention
  offline: "#7D8189", // grey
  learning: "#A8957A", // sand: still learning its normal
};
export function twinState(m: Machine): Twin {
  const op = m.operating;
  if (op && (op.running === false || op.sensor === "lost")) return "offline";
  if (m.status === "no_data" || !m.latest) return "offline";
  if (m.status === "alarm" || m.status === "early_match") return "alert";
  if (m.status === "watch") return "watch";
  if (m.status === "learning") return "learning";
  return "normal";
}
/** Is it turning? Only a confirmed stop stops the animation; an unknown state keeps the last known one. */
export function isRunning(m: Machine): boolean {
  return m.operating?.running !== false;
}
/** Short words for the twin's labels (never a health %: risk is shown against its own alarm level). */
export function twinWords(m: Machine): string {
  const op = m.operating;
  if (op?.running === false) return "stopped";
  if (op?.sensor === "lost") return `no signal · last ${fmtClock(op.last_ts, false)}`;
  if (m.status === "no_data" || !m.latest) return "no reading yet";
  if (m.status === "learning")
    return m.learning ? `learning · day ${m.learning.day}/${m.learning.of}` : "learning";
  const r = m.risk3 ?? m.latest.risk;
  const x = `${timesAlarm(r)} alarm`;
  if (m.status === "alarm") return `alert · ${x}`;
  if (m.status === "early_match") return "matches a known fault";
  if (m.status === "watch") return `watch · ${x}`;
  return `normal · ${x}`;
}
