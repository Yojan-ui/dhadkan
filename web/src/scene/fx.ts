import { useRef } from "react";

/** Memo keyed by a string: recompute only when the key changes (not on every new array). */
export function useKeyed<T>(key: string, make: () => T): T {
  const r = useRef<{ k: string; v: T } | null>(null);
  if (r.current === null || r.current.k !== key) r.current = { k: key, v: make() };
  return r.current.v;
}

export const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : 1 - Math.pow(1 - t, 3));
