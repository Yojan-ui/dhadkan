// The owner's phone check (/record): the accelerometer's measured rate and "phone moved", the audio checks before
// upload, the sticker token in the URL fragment, and the body /api/ingest/reading expects.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  audioProblem,
  motionStats,
  phoneBody,
  stickerToken,
  type MotionSample,
  type PhonePending,
} from "../src/screens/phoneCore.ts";

/** A still phone on a running motor: gravity on z plus a small vibration, sampled at `hz`. */
function still(hz: number, seconds = 10, wobble = 0.05): MotionSample[] {
  const n = Math.round(hz * seconds);
  return Array.from({ length: n }, (_, i) => ({
    t: (i * 1000) / hz,
    x: wobble * Math.sin(i * 2.1),
    y: wobble * Math.cos(i * 1.3),
    z: 9.81 + wobble * Math.sin(i * 0.7),
  }));
}

test("the sample rate is measured from the event times", () => {
  for (const hz of [60, 100, 200]) {
    const m = motionStats(still(hz));
    assert.ok(m.available && Math.abs((m.rate_hz ?? 0) - hz) < 0.5, `${hz} -> ${m.rate_hz}`);
    assert.equal(m.moved, false);
    assert.ok((m.rms ?? 1) < 0.1);
  }
});

test("no motion events: not available, never 'moved'", () => {
  assert.deepEqual(motionStats([]), { available: false, rate_hz: null, n: 0, rms: null, moved: false });
});

test("shaking or tilting the phone counts as moved", () => {
  const shaken = still(60).map((s, i) => ({ ...s, x: s.x + (i % 2 ? 3 : -3) }));
  assert.equal(motionStats(shaken).moved, true);
  const tilted = still(60).map((s, i) =>
    i > 300 ? { ...s, y: 9.81 * Math.sin(0.5), z: 9.81 * Math.cos(0.5) } : s,
  );
  assert.equal(motionStats(tilted).moved, true);
});

test("clipping and silence are caught before upload", () => {
  const n = 16000;
  const hum = new Float32Array(n).map((_, i) => 0.2 * Math.sin(i / 5));
  assert.equal(audioProblem(hum), null);
  assert.equal(audioProblem(new Float32Array(n).map((_, i) => (i % 2 ? 1 : -1))), "too_loud");
  assert.equal(audioProblem(new Float32Array(n)), "too_quiet");
});

test("the sticker token is read from the fragment only", () => {
  assert.equal(stickerToken("#t=0123456789abcdef0123456789abcdef"), "0123456789abcdef0123456789abcdef");
  assert.equal(stickerToken(""), null);
  assert.equal(stickerToken("#t=<script>"), null);
});

test("the upload body is a signed reading with a phone block", () => {
  const p: PhonePending = {
    key: "phone-1:7",
    machine: "A-F1",
    device: "phone-1",
    seq: 7,
    ts: 1,
    samples_b64: "AAA=",
    motion: { available: true, rate_hz: 60, n: 600, rms: 0.02, moved: false },
    trial: { id: "fan-1", phase: "coin", n: 2 },
  };
  const b = phoneBody(p);
  assert.equal(b.kind, "audio");
  assert.equal(b.source, "live");
  assert.equal(b.sr, 16000);
  assert.deepEqual(b.phone, { motion: p.motion, trial: p.trial });
  assert.equal("trial" in phoneBody({ ...p, trial: undefined }).phone, false);
});
