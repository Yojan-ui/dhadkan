// The twin's visual state comes only from backend fields; a lost sensor is never shown as stopped.
import { test } from "node:test";
import assert from "node:assert/strict";
import { isRunning, twinState, twinWords } from "../src/theme.ts";
import type { Alert, Machine, Meta, PlantEdge, State } from "../src/api.ts";
import { loopSteps } from "../src/ui/loop.ts";
import { tourSteps } from "../src/ui/tourSteps.ts";
import { readFileSync } from "node:fs";
import {
  cascadeEdges,
  downstream,
  inPowerCut,
  sharedFeeds,
  sharedWords,
  touching,
} from "../src/scene/plant.ts";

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

// ---- plant graph (SIMULATED layout): what stops downstream, shared feeds, power cuts

const plantJson = JSON.parse(readFileSync(new URL("../../data/sim/plant.json", import.meta.url), "utf-8"));
const edgesOf = (f: string): PlantEdge[] =>
  plantJson.factories[f].edges.map(([from, to, kind]: string[]) => ({ from, to, kind }));

test("a blower stopping starves the mill, the flour blower and dispatch, in order", () => {
  const c = edgesOf("C");
  assert.deepEqual(downstream(c, "C-F1"), [
    { id: "C-G1", depth: 1 },
    { id: "C-F2", depth: 2 },
    { id: "C-out", depth: 3 },
  ]);
  assert.deepEqual(
    cascadeEdges(c, "C-F1").map((e) => `${e.from}>${e.to}`),
    ["C-F1>C-G1", "C-G1>C-F2", "C-F2>C-out"],
  );
});

test("power, air and water never carry a stop; duty / standby pumps stop nothing", () => {
  assert.deepEqual(downstream(edgesOf("A"), "A-P1"), []);
  assert.deepEqual(downstream(edgesOf("A"), "A-tr"), []); // a transformer is scenery: not monitored
  assert.deepEqual(downstream(edgesOf("A"), "nope"), []);
});

test("a loop in the material edges terminates", () => {
  const loop: PlantEdge[] = [
    { from: "a", to: "b", kind: "material" },
    { from: "b", to: "a", kind: "material" },
  ];
  assert.deepEqual(downstream(loop, "a"), [{ id: "b", depth: 1 }]);
});

test("shared feeds and the words for them match the backend's rule", () => {
  const a = edgesOf("A");
  const ms = new Set(Object.keys(plantJson.factories.A.machines));
  assert.deepEqual(sharedFeeds(a, ms, "A-P1"), { power: ["A-P2"], water: ["A-P2"] });
  assert.equal(
    sharedWords({ power: ["A-P2"] }, (id) => (id === "A-P2" ? "Pump 2" : id)),
    "shares power with Pump 2",
  );
  assert.ok(touching(a, "A-G1").every((e) => e.from === "A-G1" || e.to === "A-G1"));
});

test("power cuts follow the factory clock, including windows over midnight", () => {
  assert.equal(inPowerCut("2026-11-10T14:30", [["14:00", "16:00"]]), true);
  assert.equal(inPowerCut("2026-11-10T16:00", [["14:00", "16:00"]]), false);
  assert.equal(inPowerCut("2026-11-10T23:30", [["23:00", "01:00"]]), true);
  assert.equal(inPowerCut(null, [["14:00", "16:00"]]), false);
});

// ---- the repair loop tracker: steps are done only on recorded evidence; simulated steps say so

test("repair loop: nothing is done without evidence, and the MOCK / DEMO steps are labelled", () => {
  const steps = loopSteps(base, [], [], null);
  assert.equal(steps.length, 7);
  assert.ok(steps.every((s) => !s.done));
  assert.match(steps.find((s) => s.key === "part")?.note ?? "", /MOCK/);
  assert.match(steps.find((s) => s.key === "verified")?.note ?? "", /DEMO/);
});

test("repair loop: a dry-run alert counts as sent and says dry run; the owner's 1 and a verified repair count", () => {
  const alert = {
    machine: "A-P1",
    kind: "alert",
    status: "dry_run",
    choice: "book",
    reply: "1",
  } as unknown as Alert;
  const fixed = m({
    maintenance: {
      job_booked: true,
      job_status: "sent",
      last_repair: { at: "2026-11-25", outcome: "fixed" },
    },
  });
  const steps = Object.fromEntries(loopSteps(fixed, [alert], [], null).map((s) => [s.key, s]));
  assert.equal(steps.alert.done, true);
  assert.equal(steps.alert.note, "dry run");
  assert.equal(steps.owner.done, true);
  assert.equal(steps.booked.done, true);
  assert.equal(steps.verified.done, true);
  assert.equal(steps.part.done, false); // no MOCK order recorded
});

// ---- the walkthrough: eight steps, ends on the whole view, never claims rupees the backend did not give

test("walkthrough: eight steps from the whole floor back to it, rupees only from the plant payload", () => {
  const plant = JSON.parse(readFileSync(new URL("../../data/sim/plant.json", import.meta.url), "utf-8"));
  const ids = Object.values(plant.factories as Record<string, { machines: Record<string, unknown> }>).flatMap(
    (f) => Object.keys(f.machines),
  );
  const machines = ids.map((id) => m({ id, name: id, factory: id[0], status: "ok" }));
  const whatif = Object.fromEntries(
    ids.map((id) => [
      id,
      {
        stops: id === "C-F1" ? ["C-G1"] : [],
        stops_all: [],
        shared: {},
        downtime_h: 12,
        machines_stopped: 0,
        extra_workers_idle: 0,
        alone_inr: 111,
        extra_idle_inr: 0,
        with_stops_inr: 222,
        planned_saves_inr: 333,
        planned_saves_h: 4,
        basis: "estimate · simulated layout · assumptions in costs.json",
      },
    ]),
  );
  const state = { machines, alerts: [], demo: { on: false, phase: "" }, whatsapp: { provider: "dry_run" } };
  const meta = { factories: [{ id: "A", name: "A" }], plant: { label: "simulated layout", whatif } };
  const steps = tourSteps(state as unknown as State, meta as unknown as Meta);
  assert.equal(steps.length, 8);
  assert.equal(steps[0].view.kind, "cluster");
  assert.equal(steps[7].view.kind, "cluster");
  const cas = steps.find((s) => s.key === "cascade");
  assert.equal(cas?.whatIf, "C-F1");
  assert.deepEqual(
    cas?.rupees?.map((r) => r.inr),
    [111, 222],
  );
  for (const s of steps) for (const r of s.rupees ?? []) assert.ok([111, 222, 333].includes(r.inr));
  assert.ok(steps.every((s) => !/sent to|sending/i.test(s.body) || /sends nothing/.test(s.body)));
});
