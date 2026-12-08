// The live recorder's encoding: what the phone sends must be exactly what /api/ingest/reading decodes.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  base64,
  level,
  readingBody,
  resample,
  sendOrder,
  SR,
  toInt16,
  type Pending,
} from "../src/screens/recorderCore.ts";

test("int16 little-endian, clipped to -1..1", () => {
  const b = toInt16(new Float32Array([0, 1, -1, 2, 0.5]));
  const v = new DataView(b.buffer);
  assert.deepEqual(
    [0, 1, 2, 3, 4].map((i) => v.getInt16(i * 2, true)),
    [0, 32767, -32767, 32767, 16384],
  );
});

test("base64 matches the standard encoding for every remainder", () => {
  for (const s of ["", "a", "ab", "abc", "abcd", "Dhadkan live ✓"]) {
    const bytes = new TextEncoder().encode(s);
    assert.equal(base64(bytes), Buffer.from(bytes).toString("base64"));
  }
});

test("resample 48 kHz to 16 kHz keeps the length and a low tone", () => {
  const n = 48000;
  const x = new Float32Array(n);
  for (let i = 0; i < n; i++) x[i] = Math.sin((2 * Math.PI * 100 * i) / 48000);
  const y = resample(x, 48000);
  assert.equal(y.length, SR);
  const peak = Math.max(...Array.from(y.slice(1000, 2000)).map(Math.abs));
  assert.ok(peak > 0.9 && peak <= 1.0, `peak ${peak}`);
  assert.equal(resample(x, SR), x); // already 16 kHz: untouched
});

test("level meter: silence is empty, full scale is full", () => {
  assert.equal(level(new Float32Array(100)).bar, 0);
  assert.ok(level(new Float32Array(100).fill(1)).bar > 0.99);
});

test("queued clips are sent oldest first with the idempotency key", () => {
  const p = (seq: number, ts: number): Pending => ({
    key: `d:${seq}`,
    machine: "A-F1",
    device: "d",
    seq,
    ts,
    samples_b64: "",
  });
  assert.deepEqual(
    sendOrder([p(3, 30), p(1, 10), p(2, 10)]).map((x) => x.seq),
    [1, 2, 3],
  );
  const body = readingBody(p(7, 70));
  assert.deepEqual(
    [body.device, body.seq, body.source, body.kind, body.sr],
    ["d", 7, "live", "audio", 16000],
  );
});

// ---- signed readings: the page's HMAC matches server/devicekeys.sign byte for byte
import { importKey, signature, signedHeaders } from "../src/screens/recorderCore.ts";

test("the recorder signs exactly as the server checks (HMAC-SHA256 of ts, newline, body)", async () => {
  const key = await importKey("11".repeat(32));
  // python: server.devicekeys.sign(bytes.fromhex("11"*32), "1795000000", b'{"a":1}')
  assert.equal(
    await signature(key, "1795000000", '{"a":1}'),
    "86fce24b7739b94d4cb4eefec7541f7728fe8a22399e3c2ade47bc798466d63e",
  );
  const h = await signedHeaders("phone-1", key, '{"a":1}', 1795000000 * 1000);
  assert.equal(h["X-Dhadkan-Ts"], "1795000000");
  assert.deepEqual(await signedHeaders("phone-1", null, "{}"), {});
});

// ---- the trace names every engine honestly
import { engineWord } from "../src/cc/engine.ts";

test("the trace labels each engine (Granite, rules, code, template, opt-in cloud writer)", () => {
  assert.equal(engineWord("granite", "ibm/granite4.2:8b-q3_K_M"), "Granite · ibm/granite4.2:8b-q3_K_M");
  assert.equal(engineWord("rules", null), "rules (fixed plan)");
  assert.equal(engineWord("code", null), "code (fixed step)");
  assert.equal(engineWord("template", null), "template (faults.yaml)");
  assert.equal(engineWord("lyzr (cloud, opt-in)", null), "lyzr (cloud, opt-in)");
});

import { driverWord } from "../src/cc/engine.ts";

test("a case says who drives it", () => {
  assert.equal(driverWord("planner"), "planner");
  assert.equal(driverWord("alert"), "waiting for the owner's answer");
  assert.equal(driverWord("rules"), "fixed plan");
  assert.equal(driverWord(null), "fixed plan");
});

test("wavFile writes a 16 kHz mono PCM16 WAV header the server can read", async () => {
  const { wavFile } = await import("../src/screens/recorderCore.ts");
  const w = wavFile(new Float32Array([0, 0.5, -1]));
  const v = new DataView(w.buffer);
  const tag = (o: number) => String.fromCharCode(...w.subarray(o, o + 4));
  assert.deepEqual([tag(0), tag(8), tag(12), tag(36)], ["RIFF", "WAVE", "fmt ", "data"]);
  assert.equal(v.getUint32(4, true), w.length - 8);
  assert.deepEqual([v.getUint16(20, true), v.getUint16(22, true), v.getUint32(24, true)], [1, 1, 16000]);
  assert.equal(v.getUint32(40, true), 6);
  assert.equal(v.getInt16(46, true), 16384);
});
