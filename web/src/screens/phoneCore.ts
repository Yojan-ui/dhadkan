// Pure parts of the owner's phone check (/record): tested in web/tests/phone.test.ts. No browser APIs, no imports
// (node runs the tests on this file as it is).

export const SR = 16000; // the server's model rate (edge/config.SR), as recorderCore

export const CHECK_S = 10;
// The phone moved: shaking or lifting it gives well over this (m/s², gravity removed); a running motor under a
// still phone gives a fraction of it. A tilt of more than MOVED_TILT_DEG between the first and last second
// also counts (the phone slid or was picked up).
export const MOVED_RMS = 1.5;
export const MOVED_TILT_DEG = 15;
export const TOO_QUIET_DB = -55;
export const CLIP_SHARE = 0.001; // edge/summary: more clipped samples than this and the reading is not clean

export interface MotionSample {
  t: number; // ms (event timeStamp or performance.now)
  x: number;
  y: number;
  z: number; // accelerationIncludingGravity, m/s²
}
export interface MotionStats {
  available: boolean;
  rate_hz: number | null; // measured from the event times, never assumed
  n: number;
  rms: number | null;
  moved: boolean;
}

const mean = (s: MotionSample[]) => {
  const n = Math.max(1, s.length);
  return {
    x: s.reduce((a, p) => a + p.x, 0) / n,
    y: s.reduce((a, p) => a + p.y, 0) / n,
    z: s.reduce((a, p) => a + p.z, 0) / n,
  };
};

function angleDeg(a: { x: number; y: number; z: number }, b: { x: number; y: number; z: number }) {
  const na = Math.hypot(a.x, a.y, a.z);
  const nb = Math.hypot(b.x, b.y, b.z);
  if (!na || !nb) return 0;
  const c = (a.x * b.x + a.y * b.y + a.z * b.z) / (na * nb);
  return (Math.acos(Math.max(-1, Math.min(1, c))) * 180) / Math.PI;
}

/** Sample rate, RMS around the mean (the mean is gravity for a still phone) and "moved". */
export function motionStats(s: MotionSample[]): MotionStats {
  if (s.length < 2) return { available: false, rate_hz: null, n: s.length, rms: null, moved: false };
  const span = (s[s.length - 1].t - s[0].t) / 1000;
  const rate = span > 0 ? (s.length - 1) / span : null;
  const m = mean(s);
  const rms = Math.sqrt(
    s.reduce((a, p) => a + (p.x - m.x) ** 2 + (p.y - m.y) ** 2 + (p.z - m.z) ** 2, 0) / s.length,
  );
  const sec = rate ? Math.max(2, Math.round(rate)) : Math.max(2, Math.floor(s.length / 10));
  const tilt = angleDeg(mean(s.slice(0, sec)), mean(s.slice(-sec)));
  return {
    available: true,
    rate_hz: rate === null ? null : Math.round(rate * 10) / 10,
    n: s.length,
    rms: Math.round(rms * 1000) / 1000,
    moved: rms > MOVED_RMS || tilt > MOVED_TILT_DEG,
  };
}

/** The 10 s check taken from the middle of a longer upload (the start and end are often the phone being handled). */
export function middle(x: Float32Array, n: number): Float32Array {
  if (x.length <= n) return x;
  const a = Math.floor((x.length - n) / 2);
  return x.slice(a, a + n);
}
export const MIN_UPLOAD_S = 8; // server/phone.MIN_CHECK_S
export const NO_MOTION: MotionStats = { available: false, rate_hz: null, n: 0, rms: null, moved: false };

export type AudioProblem = "too_loud" | "too_quiet" | null;
/** Before upload: clipping (too loud or too noisy for the microphone) or nothing heard. */
export function audioProblem(x: Float32Array): AudioProblem {
  let clipped = 0;
  let s = 0;
  for (let i = 0; i < x.length; i++) {
    const a = Math.abs(x[i]);
    if (a >= 0.99) clipped++;
    s += x[i] * x[i];
  }
  if (clipped / Math.max(1, x.length) > CLIP_SHARE) return "too_loud";
  const db = 10 * Math.log10(s / Math.max(1, x.length) + 1e-12);
  return db < TOO_QUIET_DB ? "too_quiet" : null;
}

export interface Trial {
  id: string;
  phase: "learn" | "healthy" | "coin";
  n: number;
}
export interface PhonePending {
  key: string; // device:seq, the server's idempotency key
  machine: string;
  device: string;
  seq: number;
  ts: number;
  samples_b64: string;
  motion: MotionStats;
  trial?: Trial;
}

export function phoneBody(p: PhonePending) {
  return {
    device: p.device,
    seq: p.seq,
    machine: p.machine,
    kind: "audio",
    sr: SR,
    samples_b64: p.samples_b64,
    source: "live",
    ts: p.ts,
    phone: { motion: p.motion, ...(p.trial ? { trial: p.trial } : {}) },
  };
}

export const offline = (e: unknown) => String((e as Error)?.message ?? e).includes("Failed to fetch");

/** The sticker's token is in the URL fragment (#t=...), so the page request never carries it. */
export function stickerToken(hash: string): string | null {
  const m = /(?:^#|&)t=([0-9a-f]{16,64})/.exec(hash);
  return m ? m[1] : null;
}

export type Lang = "en" | "hi";
export const P = {
  title: { en: "Machine check", hi: "मशीन जाँच" },
  badge: { en: "LIVE (phone)", hi: "लाइव (फ़ोन)" },
  machine: { en: "Machine", hi: "मशीन" },
  pick: { en: "Pick the machine, or scan its sticker", hi: "मशीन चुनें, या उसका स्टिकर स्कैन करें" },
  place: {
    en: "Lay the phone flat on the machine's sticker, screen up, microphone end towards the motor. Same spot every time, touching the metal.",
    hi: "फ़ोन को मशीन के स्टिकर पर सीधा रखें, स्क्रीन ऊपर, माइक वाला सिरा मोटर की ओर। हर बार उसी जगह, धातु से सटा हुआ।",
  },
  upload: { en: "Or upload a recording", hi: "या रिकॉर्डिंग अपलोड करें" },
  uploadHint: {
    en: "Record 10 seconds or more with the phone's voice recorder near the machine, then pick the file here.",
    hi: "मशीन के पास फ़ोन के वॉइस रिकॉर्डर से 10 सेकंड या ज़्यादा रिकॉर्ड करें, फिर यहाँ फ़ाइल चुनें।",
  },
  tooShort: {
    en: "That recording is shorter than 8 seconds. Record at least 10 seconds.",
    hi: "यह रिकॉर्डिंग 8 सेकंड से छोटी है। कम से कम 10 सेकंड रिकॉर्ड करें।",
  },
  decodeFailed: {
    en: "This file could not be read as audio. Try a different recording (m4a, mp3, wav or ogg).",
    hi: "यह फ़ाइल ऑडियो की तरह नहीं पढ़ी जा सकी। दूसरी रिकॉर्डिंग आज़माएँ (m4a, mp3, wav या ogg)।",
  },
  sentWa: { en: "Sending on WhatsApp to", hi: "WhatsApp पर भेज रहे हैं:" },
  waStatus: { en: "WhatsApp", hi: "WhatsApp" },
  whySound: { en: "What changed:", hi: "क्या बदला:" },
  vsNormal: { en: "vs its normal", hi: "सामान्य से" },
  whyDetector: { en: "Detector (this machine's own normal):", hi: "डिटेक्टर (इसी मशीन की सामान्य आवाज़ से):" },
  whyClassifier: {
    en: "Classifier (trained on real machine faults):",
    hi: "क्लासिफ़ायर (असली मशीन खराबियों पर सीखा):",
  },
  clfFaulty: { en: "faulty", hi: "खराब" },
  clfHealthy: { en: "healthy", hi: "ठीक" },
  waDry: {
    en: "WhatsApp message written but not sent: WhatsApp is not set up on this server (dry run).",
    hi: "WhatsApp संदेश बना, पर भेजा नहीं: इस सर्वर पर WhatsApp सेट नहीं है (ड्राई रन)।",
  },
  waNoContact: {
    en: "No WhatsApp number to send to: add one on the site's Record with phone panel.",
    hi: "भेजने के लिए WhatsApp नंबर नहीं: साइट के Record with phone पैनल में नंबर डालें।",
  },
  start: { en: "Check (10 seconds)", hi: "जाँचें (10 सेकंड)" },
  listening: { en: "Listening. Don't touch the phone.", hi: "सुन रहे हैं। फ़ोन को न छुएँ।" },
  learning: { en: "Learning its normal", hi: "सामान्य आवाज़ सीख रहे हैं" },
  check: { en: "check", hi: "जाँच" },
  of: { en: "of", hi: "में से" },
  learned: { en: "Normal learned from 3 phone checks", hi: "3 फ़ोन जाँच से सामान्य आवाज़ सीखी" },
  saved: {
    en: "Saved. More checks needed to learn its normal:",
    hi: "सेव हुआ। सामान्य आवाज़ सीखने के लिए और जाँच:",
  },
  ok: { en: "Sounds like its normal", hi: "सामान्य जैसी आवाज़" },
  flag: {
    en: "Different from its normal. Dhadkan will tell you the next step.",
    hi: "सामान्य से अलग। धड़कन अगला कदम बताएगा।",
  },
  score: { en: "× its alarm level", hi: "× अलार्म स्तर" },
  moved: {
    en: "The phone moved. Place it on the motor and check again.",
    hi: "फ़ोन हिल गया। मोटर पर रखकर फिर जाँचें।",
  },
  too_loud: {
    en: "Too loud or too noisy for the microphone. Move the phone a little away from the noise and check again.",
    hi: "माइक के लिए बहुत तेज़ या शोर। फ़ोन थोड़ा हटाकर फिर जाँचें।",
  },
  too_quiet: { en: "Nothing heard. Is the machine running?", hi: "कुछ सुनाई नहीं दिया। क्या मशीन चल रही है?" },
  otherPhone: {
    en: "A different phone learned this machine's normal; the score may shift.",
    hi: "इस मशीन की सामान्य आवाज़ दूसरे फ़ोन ने सीखी थी; स्कोर बदल सकता है।",
  },
  still: { en: "Phone stayed still", hi: "फ़ोन स्थिर रहा" },
  noMotion: { en: "No motion sensor (or not allowed)", hi: "मोशन सेंसर नहीं (या अनुमति नहीं)" },
  accel: {
    en: "accelerometer, only checks the phone stayed still; the score comes from the microphone",
    hi: "एक्सेलेरोमीटर, सिर्फ़ फ़ोन स्थिर रहा यह देखता है; स्कोर माइक से आता है",
  },
  queued: { en: "waiting to send (offline)", hi: "भेजने का इंतज़ार (ऑफ़लाइन)" },
  last: { en: "Last checks", hi: "पिछली जाँच" },
  needHttps: {
    en: "The microphone and motion sensor need HTTPS on a phone. Open the link from .\\dev.ps1 tunnel.",
    hi: "फ़ोन पर माइक और मोशन सेंसर के लिए HTTPS चाहिए। .\\dev.ps1 tunnel वाला लिंक खोलें।",
  },
  micDenied: {
    en: "Microphone blocked. Allow it for this site in the browser settings, then reload.",
    hi: "माइक बंद है। ब्राउज़र सेटिंग में इस साइट के लिए माइक चालू करें, फिर पेज दोबारा खोलें।",
  },
  micStopped: {
    en: "The microphone stopped (a call, or the screen locked). Keep this page open and tap Check again.",
    hi: "माइक बीच में रुक गया (कॉल आई या स्क्रीन बंद हुई)। यह पेज खुला रखें और फिर से जाँच दबाएँ।",
  },
  recorderFeeds: {
    en: "The live recorder feeds this machine; stop it there first.",
    hi: "इस मशीन को लाइव रिकॉर्डर चला रहा है; पहले उसे वहाँ रोकें।",
  },
} as const;
export const p = (k: keyof typeof P, lang: Lang) => P[k][lang];
