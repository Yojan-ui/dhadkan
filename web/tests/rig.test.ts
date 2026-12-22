// The 3D floor's motion (scene/rig.ts): it must never jump. Run: npm test (Node's built-in runner).
import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import { hundredths, MAX_DT, pose, Rig, WRAP, type Motion } from "../src/scene/rig.ts";

const at = (m: Motion, run: { angle?: number; stroke?: number; speed?: number; score?: number }) => {
  const p = new THREE.Vector3(0.3, 0.2, 0.1),
    q = new THREE.Quaternion();
  pose(m, { angle: 0, stroke: 0, speed: 1, score: 0, ...run }, p, q);
  return { p, q };
};
const same = (a: ReturnType<typeof at>, b: ReturnType<typeof at>) => {
  assert.ok(a.p.distanceTo(b.p) < 1e-6, `moved ${a.p.distanceTo(b.p)}`);
  assert.ok(1 - Math.abs(a.q.dot(b.q)) < 1e-9, "turned");
};

test("no piece jumps when the angles wrap, whatever its gear ratio", () => {
  for (const rate of [1, 0.3, 0.33, 0.5, -0.3, (0.3 * 22) / 20, 1.7])
    for (const k of ["spin", "swing", "slide"] as const) {
      const m: Motion = { k, axis: "x", at: [0, 0.1, 0], amp: 0.2, ph: 0.4, rate };
      same(at(m, { angle: 0, stroke: 0 }), at(m, { angle: WRAP, stroke: WRAP }));
    }
});

test("a turning machine moves by the same small step every frame, also across the wrap", () => {
  const rig = new Rig(1);
  rig.run[0] = WRAP - 0.1;
  let before = rig.run[0];
  for (let i = 0; i < 10; i++) {
    rig.turn(0, 1 / 60, 3.8, 6);
    const step = (rig.run[0] - before + WRAP) % WRAP;
    assert.ok(Math.abs(step - 3.8 / 60) < 1e-3, `step ${step}`);
    before = rig.run[0];
  }
  assert.ok(rig.run[0] < 1, "wrapped");
});

test("a pause in the background cannot fling the machines forward", () => {
  assert.ok(MAX_DT <= 0.05);
});

test("rates are kept in hundredths, so every motion lands on a whole turn", () => {
  assert.equal(hundredths(0.33333), 0.33);
  for (const r of [0.33, 0.3, 1, 0.5]) {
    const turns = (hundredths(r) * WRAP) / (2 * Math.PI);
    assert.ok(Math.abs(turns - Math.round(turns)) < 1e-9);
  }
});

test("a louvre opens with the speed, and a dial's needle follows the live score", () => {
  const vane: Motion = { k: "vane", axis: "x", at: [0.3, 0.2, 0.1], amp: -0.95 };
  const angle = (r: ReturnType<typeof at>) => 2 * Math.acos(Math.min(1, Math.abs(r.q.w)));
  assert.ok(angle(at(vane, { speed: 0 })) < 1e-6);
  assert.ok(Math.abs(angle(at(vane, { speed: 1 })) - 0.95) < 1e-6);
  const needle: Motion = { k: "needle", axis: "z", at: [0.3, 0.2, 0.1], amp: 1.2 };
  assert.ok(Math.abs(angle(at(needle, { score: 1 })) - 1.2) < 1e-6);
});

test("a few machines more do not change the shaders", () => {
  assert.equal(new Rig(17).size, new Rig(30).size);
});
