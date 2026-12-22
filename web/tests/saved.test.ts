// Settings kept in the browser: a browser that blocks storage must not stop the page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { saved } from "../src/saved.ts";

const set = (s: unknown) =>
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    get: () => {
      if (s === null) throw new Error("SecurityError: storage is blocked");
      return s;
    },
  });

test("a setting is kept and read back", () => {
  const box = new Map<string, string>();
  set({ getItem: (k: string) => box.get(k) ?? null, setItem: (k: string, v: string) => box.set(k, v) });
  assert.equal(saved("k"), null);
  assert.equal(saved("k", "3d"), "3d");
  assert.equal(saved("k"), "3d");
});

test("blocked storage: the value is used for now and nothing throws", () => {
  set(null);
  assert.equal(saved("k"), null);
  assert.equal(saved("k", "3d"), "3d");
});
