// A setting kept in this browser. Where storage is blocked (private windows, strict settings) it is simply not kept.
export function saved(key: string, value?: string): string | null {
  try {
    if (value !== undefined) localStorage.setItem(key, value);
    return localStorage.getItem(key);
  } catch {
    return value ?? null;
  }
}
