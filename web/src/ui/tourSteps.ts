// "How it works": the walkthrough's steps, built from the live state and the plant payload (pure, tested).
// Each step names where the camera goes (an existing view), whether Connections / a cascade show, and
// one short card. Numbers come from the backend (meta.plant.whatif: server/costs.py over costs.json);
// Hindi lines only where the app already has the copy (the fault's name, the alert that went out).
import type { Alert, Machine, Meta, State } from "../api";
import type { View } from "../scene/CameraRig";

export interface TourStep {
  key: string;
  title: string;
  body: string;
  hi?: string;
  view: View;
  connections: boolean;
  whatIf: string | null;
  /** extra content the card shows */
  show?: "bubble" | "loop" | "demo";
  rupees?: { label: string; inr: number }[];
  hours?: number;
  basis?: string;
}

/** The machine the story follows: the demo machine, else the first alerting one, else the first. */
export function tourMachine(state: State): Machine | undefined {
  const ms = state.machines;
  return (
    ms.find((m) => m.id === state.demo.machine) ??
    ms.find((m) => m.status === "alarm" || m.status === "early_match") ??
    ms.find((m) => m.id === "A-G1") ??
    ms[0]
  );
}

export function lastAlert(alerts: Alert[], id: string): Alert | undefined {
  return [...alerts].reverse().find((a) => a.machine === id && a.kind === "alert");
}

export function tourSteps(state: State, meta: Meta): TourStep[] {
  const m = tourMachine(state);
  if (!m) return [];
  const plant = meta.plant;
  const name = (id: string) => state.machines.find((x) => x.id === id)?.name ?? id;
  const shed = meta.factories.find((f) => f.id === m.factory);
  const alarm = m.status === "alarm" || m.status === "early_match";
  const calm =
    state.machines.find((x) => x.factory === m.factory && x.id !== m.id && x.status === "learning") ??
    state.machines.find((x) => x.factory === m.factory && x.id !== m.id && x.status === "ok") ??
    m;
  const wi = plant?.whatif ?? {};
  const casId = wi[m.id]?.stops.length ? m.id : Object.keys(wi).find((id) => wi[id].stops.length);
  const cas = casId ? wi[casId] : undefined;
  const mine = plant?.whatif[m.id];
  const sent = lastAlert(state.alerts, m.id);
  const layout = plant?.label ?? "simulated layout";
  return [
    {
      key: "factory",
      title: "Three small factories",
      body: `Three sheds: a textile unit, a packing unit and a flour mill. The machines' sound and vibration are real recordings; where the sheds stand and how they are linked is a ${layout}.`,
      view: { kind: "cluster" },
      connections: false,
      whatIf: null,
    },
    {
      key: "sensor",
      title: "A sensor on each machine",
      body: `A clip-on sensor (or an old phone) on each machine records a few seconds every cycle. ${shed?.name ?? "The shed"}'s gateway by the gate keeps an outbox, so readings wait out an internet cut and none are lost.`,
      view: { kind: "shed", factory: m.factory },
      connections: false,
      whatIf: null,
    },
    {
      key: "normal",
      title: "It learns each machine's normal",
      body: `For the first days it only listens: ${calm.name} learns its own normal and no alarm can fire meanwhile. Afterwards the ring under it fills toward that machine's own alarm level, not a generic limit.`,
      view: { kind: "machine", id: calm.id },
      connections: false,
      whatIf: null,
    },
    {
      key: "change",
      title: "Something changes",
      body: alarm
        ? `${m.name} has gone past its alarm level: ${m.fault_name?.en ?? "its sound has changed"}. Inside, the part the diagnosis blames glows orange; the live strip shows the score crossing its line.`
        : `Nothing on the floor is past its alarm right now. Demo mode replays a real bearing failure (NASA IMS test 2) on ${m.name}, so you can watch it cross.`,
      hi: alarm ? m.fault_name?.hi : undefined,
      view: { kind: "machine", id: m.id, close: true },
      connections: false,
      whatIf: null,
      show: alarm || state.demo.on ? undefined : "demo",
    },
    {
      key: "cascade",
      title: "What else it stops",
      body: cas
        ? `If ${name(casId as string)} stops, ${cas.stops.map(name).join(" and ")} ${cas.stops.length === 1 ? "runs" : "run"} out of work too. The amber ripple follows the material line.`
        : "No machine here feeds another, so nothing else stops.",
      view: casId ? { kind: "machine", id: casId } : { kind: "cluster" },
      connections: true,
      whatIf: casId ?? null,
      rupees: cas
        ? [
            { label: "this machine alone", inr: cas.alone_inr },
            { label: "with what it stops", inr: cas.with_stops_inr },
          ]
        : undefined,
      basis: cas?.basis,
    },
    {
      key: "whatsapp",
      title: "The owner hears on WhatsApp",
      body: sent
        ? `The alert went to the owner's phone in their language${sent.status === "dry_run" ? " (dry run: nothing left this laptop)" : ""}. Reply 1 books the mechanic. This tour sends nothing.`
        : "When a machine crosses its alarm, the owner gets one short WhatsApp in their language; reply 1 books the mechanic. No alert has gone out yet, and this tour sends nothing.",
      view: { kind: "machine", id: m.id },
      connections: false,
      whatIf: null,
      show: sent ? "bubble" : undefined,
    },
    {
      key: "loop",
      title: "The repair loop",
      body: "After the owner's 1: the mechanic is booked and the van drives the route on the road, the part is reserved at a MOCK dealer, and the repair only counts once a new recording sounds normal again. Then it goes in the khata.",
      view: { kind: "shed", factory: m.factory },
      connections: false,
      whatIf: null,
      show: "loop",
    },
    {
      key: "why",
      title: "Why it helps",
      body: mine
        ? `Caught early, a planned repair of ${m.name} instead of a breakdown saves money and hours of a stopped line.`
        : "A planned repair costs far less than a breakdown and a stopped line.",
      view: { kind: "cluster" },
      connections: false,
      whatIf: null,
      rupees: mine ? [{ label: "saved against a breakdown", inr: mine.planned_saves_inr }] : undefined,
      hours: mine?.planned_saves_h,
      basis: mine ? "estimate · assumptions in costs.json" : undefined,
    },
  ];
}
