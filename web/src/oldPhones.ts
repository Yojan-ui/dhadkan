// What browsers on older phones lack (iPhones before iOS 15.4, Chrome before 93). Without Array.at, opening "Ask" left
// a black page there; without Object.hasOwn the 3D view could not start. main.tsx loads this before anything else.
function at<T>(this: ArrayLike<T>, n = 0): T | undefined {
  const i = Math.trunc(n) || 0;
  return this[i < 0 ? this.length + i : i];
}
const add = (to: object, name: string, value: unknown) => {
  if (!(name in to)) Object.defineProperty(to, name, { value, writable: true, configurable: true });
};
for (const type of [Array, String, Float32Array, Uint8Array]) add(type.prototype, "at", at);
add(Object, "hasOwn", (o: object, key: PropertyKey) => Object.prototype.hasOwnProperty.call(o, key));

export {};
