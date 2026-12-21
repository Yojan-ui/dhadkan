// One 10-second phone check (/record and /record/trial): microphone + accelerometer, checks before upload,
// a signed upload to /api/ingest/reading, and an offline queue in IndexedDB that is resent oldest first.
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { decodeAudioFile, Mic } from "./mic";
import {
  audioProblem,
  CHECK_S,
  middle,
  MIN_UPLOAD_S,
  motionStats,
  NO_MOTION,
  offline,
  phoneBody,
  SR,
  type MotionSample,
  type MotionStats,
  type PhonePending,
  type Trial,
} from "./phoneCore";
import { base64, importKey, signedHeaders, toInt16 } from "./recorderCore";

export interface PhoneState {
  phone: boolean;
  state?: "learning" | "monitoring";
  checks: { done: number; target: number };
  learn_label?: string | null;
}
export interface Verdict {
  kind: "learning" | "normal" | "confirm" | "off";
  text: string;
  left?: number;
  risk?: number;
  likely?: string[];
  change?: {
    word: string;
    louder: boolean;
    lo_hz: number;
    hi_hz: number;
    hint: string;
    db: number | null;
  } | null;
  why?: {
    risk: number;
    change: Verdict["change"];
    classifier: { says: "faulty" | "healthy"; p_faulty: number; confidence: string } | null;
  };
  why_text?: string;
}
export interface WaSent {
  to: string;
  lang: string;
  status: string;
  body: string;
}
export interface CheckOut extends PhoneState {
  verdict: Verdict;
  verdict_hi: Verdict;
  whatsapp?: WaSent | null;
  duplicate: boolean;
  risk: number | null;
  flagged: boolean;
  other_phone: boolean;
  label: string;
  accel_note: string;
  check: { id: number; seq: number; motion: MotionStats; trial: string | null; phase: string | null };
}
export type Problem =
  "moved" | "too_loud" | "too_quiet" | "micDenied" | "recorderFeeds" | "tooShort" | "decodeFailed" | null;

// ---------------------------------------------------------------- one upload
export function pending(
  x: Float32Array,
  machine: string,
  device: string,
  seq: number,
  motion: MotionStats,
  trial?: Trial,
): PhonePending {
  return {
    key: `${device}:${seq}`,
    machine,
    device,
    seq,
    ts: Date.now() / 1000 - x.length / SR,
    samples_b64: base64(toInt16(x)),
    motion,
    ...(trial ? { trial } : {}),
  };
}

/** POST one check to /api/ingest/reading, signed with the phone's session key. Throws with .status. */
export async function postCheck<T>(p: PhonePending, key: CryptoKey | null): Promise<T> {
  const body = JSON.stringify(phoneBody(p));
  const r = await fetch("/api/ingest/reading", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await signedHeaders(p.device, key, body)) },
    body,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.detail ?? r.statusText), { status: r.status });
  return j as T;
}

// ---------------------------------------------------------------- this phone
function store(k: string, v?: string): string | null {
  try {
    if (v !== undefined) localStorage.setItem(k, v);
    return localStorage.getItem(k);
  } catch {
    return v ?? null;
  }
}
export function deviceId(): string {
  const id = store("dhadkan.device");
  if (id) return id;
  const made = "phone-" + Math.random().toString(36).slice(2, 10);
  return store("dhadkan.device", made) ?? made;
}
function nextSeq(): number {
  const n = Number(store("dhadkan.seq") ?? "0") + 1;
  return Number(store("dhadkan.seq", String(n)) ?? Date.now());
}
export const rememberToken = (mid: string, token: string) => store(`dhadkan.sticker.${mid}`, token);
const tokenOf = (mid: string) => store(`dhadkan.sticker.${mid}`);

// ---------------------------------------------------------------- offline queue
function openQueue(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    try {
      const r = indexedDB.open("dhadkan-phone", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("queue", { keyPath: "key" });
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}
function idb<T>(
  db: IDBDatabase,
  mode: IDBTransactionMode,
  fn: (s: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const req = fn(db.transaction("queue", mode).objectStore("queue"));
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

// ---------------------------------------------------------------- the accelerometer
type MotionPermission = { requestPermission?: () => Promise<string> };
async function allowMotion(): Promise<boolean> {
  const DM = (window as unknown as { DeviceMotionEvent?: MotionPermission }).DeviceMotionEvent;
  if (!DM) return false;
  if (typeof DM.requestPermission === "function") {
    try {
      return (await DM.requestPermission()) === "granted"; // iOS asks once, on a tap
    } catch {
      return false;
    }
  }
  return true;
}
function recordMotion(): () => MotionSample[] {
  const s: MotionSample[] = [];
  const on = (e: DeviceMotionEvent) => {
    const a = e.accelerationIncludingGravity;
    if (a && a.x !== null && a.y !== null && a.z !== null)
      s.push({ t: e.timeStamp || performance.now(), x: a.x, y: a.y, z: a.z });
  };
  window.addEventListener("devicemotion", on);
  return () => {
    window.removeEventListener("devicemotion", on);
    return s;
  };
}

// ---------------------------------------------------------------- the hook
/** POST signed with this phone's session key for `mid`: the server lets the phone that made a recording send
 * that one result on WhatsApp without the owner code (server/phone.py may_send). Throws with .status. */
export async function postSigned<T>(path: string, mid: string, payload: unknown): Promise<T> {
  const s = await post<{ device_key: string }>("/api/phone/session", {
    machine: mid,
    device: deviceId(),
    token: tokenOf(mid),
  });
  const body = JSON.stringify(payload);
  const r = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(await signedHeaders(deviceId(), await importKey(s.device_key), body)),
    },
    body,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.detail ?? r.statusText), { status: r.status });
  return j as T;
}

export function usePhoneCheck(machine: string | null) {
  const [busy, setBusy] = useState<"idle" | "listening" | "sending">("idle");
  const [bar, setBar] = useState(0);
  const [left, setLeft] = useState(0);
  const [result, setResult] = useState<CheckOut | null>(null);
  const [problem, setProblem] = useState<Problem>(null);
  const [error, setError] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);
  const [state, setState] = useState<PhoneState | null>(null);
  const db = useRef<IDBDatabase | null>(null);
  const device = useRef(deviceId());

  const sessionKey = useCallback(async (mid: string) => {
    const s = await post<PhoneState & { device_key: string }>("/api/phone/session", {
      machine: mid,
      device: device.current,
      token: tokenOf(mid),
    });
    setState(s);
    return importKey(s.device_key);
  }, []);

  const send = useCallback(
    async (p: PhonePending): Promise<CheckOut> => postCheck<CheckOut>(p, await sessionKey(p.machine)),
    [sessionKey],
  );

  const flush = useCallback(async () => {
    const d = db.current;
    if (!d) return;
    const all = (await idb<PhonePending[]>(d, "readonly", (s) => s.getAll())).sort((a, b) => a.ts - b.ts);
    for (const q of all) {
      try {
        const out = await send(q);
        if (q.machine === machine) setResult(out);
        await idb(d, "readwrite", (s) => s.delete(q.key));
      } catch (e) {
        if (offline(e)) break; // still offline: later
        await idb(d, "readwrite", (s) => s.delete(q.key)); // refused by the server: drop it, say why
        setError(String((e as Error).message));
      }
    }
    setQueued(await idb(d, "readonly", (s) => s.count()));
  }, [send, machine]);

  useEffect(() => {
    void openQueue().then((d) => {
      db.current = d;
      if (d) void flush();
    });
    const id = setInterval(() => void flush(), 20000);
    window.addEventListener("online", flush);
    return () => {
      clearInterval(id);
      window.removeEventListener("online", flush);
    };
  }, [flush]);

  useEffect(() => {
    setResult(null);
    setProblem(null);
    setError(null);
    if (machine) sessionKey(machine).catch((e) => setError(String((e as Error).message)));
  }, [machine, sessionKey]);

  const run = useCallback(
    async (trial?: Trial): Promise<CheckOut | null> => {
      if (!machine || busy !== "idle") return null;
      setProblem(null);
      setError(null);
      const motionOk = await allowMotion(); // on the tap: iOS only asks from a user gesture
      const mic = new Mic();
      mic.onLevel = setBar;
      try {
        await mic.start();
      } catch (e) {
        const n = (e as DOMException).name;
        if (n === "NotAllowedError" || n === "SecurityError") setProblem("micDenied");
        else setError(String(e));
        return null;
      }
      setBusy("listening");
      const t0 = Date.now();
      const tick = setInterval(
        () => setLeft(Math.max(0, CHECK_S - Math.floor((Date.now() - t0) / 1000))),
        250,
      );
      const stopMotion = motionOk ? recordMotion() : () => [];
      let x: Float32Array | null;
      try {
        x = await mic.clip(CHECK_S, () => false);
      } finally {
        clearInterval(tick);
        mic.stop();
        setBar(0);
        setLeft(0);
      }
      const motion = motionStats(stopMotion());
      if (!x) {
        setBusy("idle");
        return null;
      }
      if (motion.moved) {
        setProblem("moved");
        setBusy("idle");
        return null;
      }
      const ap = audioProblem(x);
      if (ap) {
        setProblem(ap);
        setBusy("idle");
        return null;
      }
      setBusy("sending");
      const q = pending(x, machine, device.current, nextSeq(), motion, trial);
      try {
        const out = await send(q);
        setResult(out);
        setState(out);
        return out;
      } catch (e) {
        if (offline(e) && db.current) {
          await idb(db.current, "readwrite", (s) => s.put(q)); // offline: keep it, send later
          setQueued((n) => n + 1);
        } else if ((e as { status?: number }).status === 409) setProblem("recorderFeeds");
        else setError(String((e as Error).message));
        return null;
      } finally {
        setBusy("idle");
      }
    },
    [machine, busy, send],
  );

  /** An uploaded recording instead of a live check: the middle 10 s, no motion sensor. */
  const upload = useCallback(
    async (file: File): Promise<CheckOut | null> => {
      if (!machine || busy !== "idle") return null;
      setProblem(null);
      setError(null);
      setBusy("sending");
      try {
        let x: Float32Array;
        try {
          x = await decodeAudioFile(file);
        } catch {
          setProblem("decodeFailed");
          return null;
        }
        if (x.length < MIN_UPLOAD_S * SR) {
          setProblem("tooShort");
          return null;
        }
        const cut = middle(x, CHECK_S * SR);
        const ap = audioProblem(cut);
        if (ap) {
          setProblem(ap);
          return null;
        }
        const out = await send(pending(cut, machine, device.current, nextSeq(), NO_MOTION));
        setResult(out);
        setState(out);
        return out;
      } catch (e) {
        if ((e as { status?: number }).status === 409) setProblem("recorderFeeds");
        else setError(String((e as Error).message));
        return null;
      } finally {
        setBusy("idle");
      }
    },
    [machine, busy, send],
  );

  return { busy, bar, left, result, problem, error, queued, state, run, upload };
}

// ---------------------------------------------------------------- the pages' shared bits
export interface PhoneMachine extends PhoneState {
  id: string;
  name: string;
  name_local?: string | null;
  factory: string;
  type: string;
  recorder: boolean;
}

export function usePwa() {
  useEffect(() => {
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    const link = document.createElement("link");
    link.rel = "manifest";
    link.href = "/record.webmanifest";
    document.head.appendChild(link);
    return () => link.remove();
  }, []);
}

export function useMachines() {
  const [list, setList] = useState<PhoneMachine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const reload = () =>
    get<{ machines: PhoneMachine[] }>("/api/phone/machines")
      .then((r) => setList(r.machines))
      .catch((e) => setError(String((e as Error).message)));
  useEffect(() => {
    void reload();
  }, []);
  return { list, error, reload };
}
