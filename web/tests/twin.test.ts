// The twin's visual state comes only from backend fields; a lost sensor is never shown as stopped.
import { test } from "node:test";
import assert from "node:assert/strict";
import { dayRange, isRunning, sourceWord, topVisit, twinState, twinWords } from "../src/theme.ts";
import type { Machine, Route } from "../src/api.ts";

const base = {
  id: "A-P1",
  name: "Pump 1",
  status: "ok",
  risk3: 0.6,
  latest: { tick: 3, risk: 0.6 },
  learning: null,
  operating: {
    running: true,
    run: "running",
    sensor: "live",
    last_ts: "2026-11-24T22:00",
    ticks_since: 0,
    simulated: false,
  },
} as unknown as Machine;
const m = (over: object) => ({ ...base, ...over }) as Machine;

test("states map from status and operating state", () => {
  assert.equal(twinState(base), "normal");
  assert.equal(twinState(m({ status: "watch" })), "watch");
  assert.equal(twinState(m({ status: "alarm" })), "alert");
  assert.equal(twinState(m({ status: "early_match" })), "alert");
  assert.equal(twinState(m({ status: "learning" })), "learning");
  assert.equal(twinState(m({ latest: null, status: "no_data" })), "offline");
});

test("stopped stops the animation; a lost sensor keeps the last known state and says so", () => {
  const stopped = m({
    operating: { ...base.operating, running: false, run: "stopped", sensor: "stale", simulated: true },
  });
  const lost = m({ operating: { ...base.operating, running: null, sensor: "lost", simulated: true } });
  assert.equal(twinState(stopped), "offline");
  assert.equal(isRunning(stopped), false);
  assert.equal(twinWords(stopped), "stopped");
  assert.equal(twinState(lost), "offline");
  assert.equal(isRunning(lost), true);
  assert.match(twinWords(lost), /^no signal · last /);
});

test("labels show risk against the machine's own alarm, never a health percentage", () => {
  assert.equal(twinWords(m({ status: "alarm", risk3: 1.09 })), "alert · 1.09× alarm");
  assert.doesNotMatch(twinWords(base), /%/);
});

test("a day range that ends today says so, and an open range has no invented end", () => {
  assert.equal(dayRange(0, 0), "today");
  assert.equal(dayRange(0, 0.5), "today");
  assert.equal(dayRange(0.2, 4.8), "0.2–4.8 d");
  assert.equal(dayRange(6, null), ">6 d");
  assert.equal(dayRange(1, 3, " days"), "1–3 days");
});

// The visit in the top bar (theme.ts topVisit): what the owner has not answered is a question, never "missed".
const leg = (machine: string, passed: boolean) => ({
  machine,
  factory: machine[0],
  xy_km: [0, 0] as [number, number],
  arrive: "2004-02-17T09:09",
  leave: "2004-02-17T10:09",
  passed,
});
const plan = (...legs: ReturnType<typeof leg>[]) =>
  ({ technician: "Ramesh Patil", legs }) as unknown as Route;
const ask = (machine: string, approved: number | null) => ({
  machine,
  approved,
  ts: "2004-02-17T08:12",
});
const sick = [{ id: "A-G1", status: "alarm" as const }];

test("a visit nobody has answered waits for the owner's yes, also once its time has gone by", () => {
  for (const passed of [false, true])
    assert.equal(
      topVisit(plan(leg("A-G1", passed)), [ask("A-G1", null)], sick)?.words,
      "waiting for the owner's yes",
    );
});

test("after the yes the visit is booked, with its time while that is still ahead", () => {
  assert.equal(
    topVisit(plan(leg("A-G1", false)), [ask("A-G1", 1)], sick)?.words,
    "visit booked · Tue 17 Feb 09:09",
  );
  assert.equal(topVisit(plan(leg("A-G1", true)), [ask("A-G1", 1)], sick)?.words, "visit booked");
  const well = [{ id: "A-G1", status: "ok" as const }];
  assert.equal(topVisit(plan(leg("A-G1", true)), [ask("A-G1", 1)], well), null); // done with
});

test("once the repair is done, its visit is no longer announced, though the last sound is still the old one", () => {
  const after = (at: string) => {
    const last_repair = { at, outcome: "fixed" };
    return [{ ...sick[0], maintenance: { job_booked: true, job_status: "sent", last_repair } }];
  };
  for (const passed of [false, true])
    assert.equal(topVisit(plan(leg("A-G1", passed)), [ask("A-G1", 1)], after("2004-02-17T22:52")), null);
  const earlier = topVisit(plan(leg("A-G1", true)), [ask("A-G1", 1)], after("2004-02-01T10:00"));
  assert.equal(earlier?.words, "visit booked"); // a repair from before this alert changes nothing
});

test("a no takes the visit off the bar, and the latest answer counts", () => {
  assert.equal(topVisit(plan(leg("A-G1", false)), [ask("A-G1", 0)], sick), null);
  assert.equal(
    topVisit(plan(leg("A-G1", false)), [ask("A-G1", 0), ask("A-G1", null)], sick)?.words,
    "waiting for the owner's yes",
  );
  assert.equal(topVisit(null, [], sick), null);
});

test("a planned stop nobody had to approve is the technician's next stop", () => {
  const v = topVisit(plan(leg("B-P1", true), leg("C-P1", false)), [], []);
  assert.deepEqual([v?.machine, v?.words], ["C-P1", "Ramesh's next stop · Tue 17 Feb 09:09"]);
});

test("Demo mode's bearing is named as the NASA recording it is", () => {
  const m = { ...base, name: "Loom 4", source: "ims/2nd_test/1" } as unknown as Machine;
  assert.match(sourceWord(m), /^NASA IMS test 2, bearing 1 .*Loom 4/);
});
