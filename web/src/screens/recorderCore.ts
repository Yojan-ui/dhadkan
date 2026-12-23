// Pure parts of the live recorder (no browser APIs but WebCrypto): tested in web/tests/recorder.test.ts.

export const SR = 16000; // the server's model rate (edge/config.SR)
export const CLIP_S = 10;

/** Float samples (-1..1) to little-endian int16 bytes, as /api/ingest/reading expects. */
export function toInt16(x: Float32Array): Uint8Array {
  const out = new Uint8Array(x.length * 2);
  const v = new DataView(out.buffer);
  for (let i = 0; i < x.length; i++) {
    const s = Math.max(-1, Math.min(1, x[i]));
    v.setInt16(i * 2, Math.round(s * 32767), true);
  }
  return out;
}

const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
/** Base64 without btoa (works the same in the browser, a worker and node). */
export function base64(bytes: Uint8Array): string {
  let s = "";
  let i = 0;
  for (; i + 2 < bytes.length; i += 3) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8) | bytes[i + 2];
    s += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + B64[(n >> 6) & 63] + B64[n & 63];
  }
  const rest = bytes.length - i;
  if (rest === 1) {
    const n = bytes[i] << 16;
    s += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + "==";
  } else if (rest === 2) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8);
    s += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + B64[(n >> 6) & 63] + "=";
  }
  return s;
}

/** Resample to 16 kHz: box low-pass then linear interpolation (the browser path uses OfflineAudioContext
 *  when it has one; this is the fallback and what the tests check). */
export function resample(x: Float32Array, from: number, to = SR): Float32Array {
  if (from === to) return x;
  const ratio = from / to;
  const k = Math.max(1, Math.floor(ratio));
  let y = x;
  if (k > 1) {
    y = new Float32Array(x.length);
    let acc = 0;
    for (let i = 0; i < x.length; i++) {
      acc += x[i] - (i >= k ? x[i - k] : 0);
      y[i] = acc / Math.min(i + 1, k);
    }
  }
  const n = Math.floor(x.length / ratio);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const t = i * ratio;
    const a = Math.floor(t);
    const b = Math.min(a + 1, y.length - 1);
    out[i] = y[a] + (y[b] - y[a]) * (t - a);
  }
  return out;
}

/** Loudness for the level meter: dBFS of the RMS, and 0..1 for the bar (-60 dB .. 0 dB). */
export function level(x: Float32Array): { db: number; bar: number } {
  let s = 0;
  for (let i = 0; i < x.length; i++) s += x[i] * x[i];
  const db = 10 * Math.log10(s / Math.max(1, x.length) + 1e-12);
  return { db, bar: Math.max(0, Math.min(1, (db + 60) / 60)) };
}

export interface Pending {
  key: string; // device:seq, the server's idempotency key
  machine: string;
  device: string;
  seq: number;
  ts: number;
  samples_b64: string;
}

export function readingBody(p: Pending) {
  return {
    device: p.device,
    seq: p.seq,
    machine: p.machine,
    kind: "audio",
    sr: SR,
    samples_b64: p.samples_b64,
    source: "live",
    ts: p.ts,
  };
}

// Every reading is signed (server/devicekeys.py): HMAC-SHA256(key, ts + "\n" + body), hex. The key is the
// session key /api/ingest/live/start returned for this device and machine; it lives in memory only.
const hexOf = (b: ArrayBuffer) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");

export async function importKey(hex: string): Promise<CryptoKey> {
  const raw = new Uint8Array(hex.match(/../g)?.map((h) => parseInt(h, 16)) ?? []);
  return crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
}

export async function signature(key: CryptoKey, ts: string, body: string): Promise<string> {
  return hexOf(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${ts}\n${body}`)));
}

export async function signedHeaders(
  device: string,
  key: CryptoKey | null,
  body: string,
  now = Date.now(),
): Promise<Record<string, string>> {
  const ts = String(Math.floor(now / 1000));
  return key
    ? { "X-Dhadkan-Device": device, "X-Dhadkan-Ts": ts, "X-Dhadkan-Sig": await signature(key, ts, body) }
    : {};
}

/** POST one reading, signed. Throws like api.post (the message says "Failed to fetch" when offline). */
export async function postReading<T>(p: Pending, key: CryptoKey | null): Promise<T> {
  const body = JSON.stringify(readingBody(p));
  const r = await fetch("/api/ingest/reading", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await signedHeaders(p.device, key, body)) },
    body,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.detail ?? r.statusText), { status: r.status });
  return j as T;
}

/** Oldest first, so the server sees the machine's clips in the order they were recorded. */
export function sendOrder(q: Pending[]): Pending[] {
  return [...q].sort((a, b) => a.ts - b.ts || a.seq - b.seq);
}

export type Lang = "en" | "hi";
export const T = {
  title: { en: "Live recorder", hi: "लाइव रिकॉर्डर" },
  live: { en: "LIVE, not demo", hi: "लाइव, डेमो नहीं" },
  factory: { en: "Factory", hi: "फ़ैक्ट्री" },
  machine: { en: "Machine", hi: "मशीन" },
  newMachine: { en: "Register a new machine", hi: "नई मशीन जोड़ें" },
  name: { en: "Name", hi: "नाम" },
  type: { en: "Type", hi: "प्रकार" },
  hp: { en: "Motor HP", hi: "मोटर HP" },
  add: { en: "Add machine", hi: "मशीन जोड़ें" },
  learn: { en: "Learn normal", hi: "सामान्य आवाज़ सीखें" },
  monitor: { en: "Monitor", hi: "निगरानी" },
  stop: { en: "Stop", hi: "रोकें" },
  quick: { en: "Quick learn (about 2 minutes, demo)", hi: "जल्दी सीखें (लगभग 2 मिनट, डेमो)" },
  every: { en: "A clip every", hi: "हर" },
  seconds: { en: "s", hi: "सेकंड" },
  learning: { en: "Learning its normal", hi: "सामान्य आवाज़ सीख रहे हैं" },
  monitoring: { en: "Monitoring", hi: "निगरानी चालू" },
  clips: { en: "clips", hi: "क्लिप" },
  risk: { en: "Score (1.0 = its alarm level)", hi: "स्कोर (1.0 = अलार्म स्तर)" },
  queued: { en: "waiting to send (offline)", hi: "भेजने का इंतज़ार (ऑफ़लाइन)" },
  mic: { en: "Microphone level", hi: "माइक की आवाज़" },
  micDenied: {
    en: "Microphone blocked. Allow the microphone for this site in the browser settings, then reload.",
    hi: "माइक बंद है। ब्राउज़र सेटिंग में इस साइट के लिए माइक चालू करें, फिर पेज दोबारा खोलें।",
  },
  micStopped: {
    en: "The microphone stopped (a call, or the screen locked). Keep this page open and start again.",
    hi: "माइक बीच में रुक गया (कॉल आई या स्क्रीन बंद हुई)। यह पेज खुला रखें और फिर से शुरू करें।",
  },
  needHttps: {
    en: "The microphone needs HTTPS on a phone. Open the link from .\\dev.ps1 tunnel, or use http://localhost on the laptop.",
    hi: "फ़ोन पर माइक के लिए HTTPS चाहिए। .\\dev.ps1 tunnel वाला लिंक खोलें, या लैपटॉप पर http://localhost इस्तेमाल करें।",
  },
  faultOn: { en: "Mark: fault added", hi: "निशान: खराबी डाली" },
  faultOff: { en: "Mark: fault removed", hi: "निशान: खराबी हटाई" },
  hold: {
    en: "Hold the phone near the machine, same place each time.",
    hi: "फ़ोन मशीन के पास रखें, हर बार उसी जगह।",
  },
} as const;
export const t = (k: keyof typeof T, lang: Lang) => T[k][lang];

/** A mono 16-bit PCM WAV file of these samples (the site's voice-reply try sends one: server/stt.py reads WAV). */
export function wavFile(x: Float32Array, rate = SR): Uint8Array {
  const pcm = toInt16(x);
  const out = new Uint8Array(44 + pcm.length);
  const v = new DataView(out.buffer);
  const str = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + pcm.length, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true); // PCM header size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); // bytes per second
  v.setUint16(32, 2, true); // block align
  v.setUint16(34, 16, true); // bits per sample
  str(36, "data");
  v.setUint32(40, pcm.length, true);
  out.set(pcm, 44);
  return out;
}
