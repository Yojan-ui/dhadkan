// The repair loop's steps for one machine, from what the backend recorded (pure: no React, tested).
import type { Alert, Machine, Message } from "../api";

export interface CaseRow {
  id: string;
  machine: string;
  state: string;
  outcome: string | null;
}
export interface Timeline {
  steps: { name: string; status: string }[];
  orders: { dealer: string; part: string; label: string | null }[];
  khata: { day: string; outcome: string | null; label: string | null }[];
  jobs: unknown[];
}

export interface LoopStep {
  key: string;
  label: string;
  done: boolean;
  note?: string;
}

/** The seven steps and which are done (pure; exported for tests). */
export function loopSteps(m: Machine, alerts: Alert[], messages: Message[], tl: Timeline | null): LoopStep[] {
  const mine = alerts.filter((a) => a.machine === m.id);
  const sent = mine.find((a) => a.kind === "alert" && ["sent", "dry_run", "queued"].includes(a.status));
  const said1 =
    mine.some((a) => a.choice === "book" || a.reply?.trim() === "1" || a.last_reply?.trim() === "1") ||
    messages.some((x) => x.machine === m.id && x.approved === 1);
  const booked = Boolean(m.maintenance?.job_booked) || Boolean(tl?.jobs.length);
  const order = tl?.orders[0];
  const repaired = Boolean(m.maintenance?.last_repair?.at);
  const verified = Boolean(m.maintenance?.last_repair?.outcome);
  const khata = tl?.khata[0];
  return [
    {
      key: "alert",
      label: "Alert sent",
      done: Boolean(sent),
      note:
        sent?.status === "dry_run"
          ? "dry run"
          : sent?.status === "queued"
            ? "waiting in the outbox"
            : undefined,
    },
    { key: "owner", label: "Owner said 1", done: said1 },
    { key: "booked", label: "Mechanic booked", done: booked, note: "DEMO mechanic" },
    {
      key: "part",
      label: "Part reserved",
      done: Boolean(order),
      note: order ? `MOCK dealer · ${order.dealer}` : "MOCK dealer",
    },
    { key: "repaired", label: "Repaired", done: repaired },
    {
      key: "verified",
      label: "Verified by a new recording",
      done: verified,
      note: verified
        ? `${m.maintenance?.last_repair?.outcome} · DEMO replayed readings`
        : "DEMO replayed readings",
    },
    { key: "khata", label: "Khata entry", done: Boolean(khata), note: khata?.label ?? "DEMO" },
  ];
}
