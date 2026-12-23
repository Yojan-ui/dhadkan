// What oldPhones.ts adds on a browser that lacks Array.at and Object.hasOwn (iPhones before iOS 15.4).
import { test } from "node:test";
import assert from "node:assert/strict";

test("an old browser gets Array.at and Object.hasOwn, and they behave like the real ones", async () => {
  const at = Object.getOwnPropertyDescriptor(Array.prototype, "at") ?? {};
  const hasOwn = Object.getOwnPropertyDescriptor(Object, "hasOwn") ?? {};
  Reflect.deleteProperty(Array.prototype, "at");
  Reflect.deleteProperty(Object, "hasOwn");
  try {
    await import("../src/oldPhones.ts");
    const x = [1, 2, 3];
    assert.deepEqual([x.at(-1), x.at(0), x.at(), x.at(3), x.at(-4)], [3, 1, 1, undefined, undefined]);
    assert.deepEqual([Object.hasOwn({ a: 1 }, "a"), Object.hasOwn({}, "toString")], [true, false]);
    assert.deepEqual(Object.keys(x), ["0", "1", "2"]); // nothing extra shows up in a loop
  } finally {
    Object.defineProperty(Array.prototype, "at", at);
    Object.defineProperty(Object, "hasOwn", hasOwn);
  }
});
