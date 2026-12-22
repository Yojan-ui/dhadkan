import assert from "node:assert/strict";
import { test } from "node:test";
import { due } from "../src/scene/pace.ts";

/** The gaps between drawn pictures on a screen of this refresh rate, with a little timer noise. */
function gaps(hz: number) {
  const out: number[] = [];
  let last = -Infinity;
  for (let i = 0; i < hz * 2; i++) {
    const now = (i * 1000) / hz + (i % 3) * 0.05;
    if (!due(now, last)) continue;
    if (last > -Infinity) out.push(now - last);
    last = now;
  }
  return out;
}

test("pictures are evenly spaced on every common screen", () => {
  for (const [hz, fps] of [
    [60, 60],
    [75, 75],
    [90, 90],
    [120, 60],
    [144, 72],
    [165, 82.5],
    [240, 80],
  ]) {
    const g = gaps(hz);
    assert.ok(Math.max(...g) - Math.min(...g) < 0.3, `${hz} Hz is uneven`);
    assert.ok(Math.abs(1000 / (g.reduce((a, b) => a + b) / g.length) - fps) < 0.5, `${hz} Hz is not ${fps}`);
  }
});
