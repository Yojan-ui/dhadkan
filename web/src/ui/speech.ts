// Speaking and listening for "Ask Dhadkan". A server with its own natural voices and speech-to-text (the owner's
// computer) does both itself; elsewhere the browser's own voice and speech service are used, where it has the language.
import type { Lang } from "../langs";

/** An answer for the ear: its text in letters a voice can read, and how this server's own voice sounds for it. */
export interface Say {
  id: string;
  lang: Lang;
  text: string;
  sounds: "natural" | "robotic" | "none";
}

// Language tags a browser may know, best first. A language without its own voice or recogniser is read or heard by the
// one of a close relative in the same letters (Bhojpuri by Hindi); no close relative, no entry.
const OWN: Partial<Record<Lang, string[]>> = {
  en: ["en-IN", "en"],
  hi: ["hi"],
  hi_latn: ["hi"],
  mr: ["mr"],
  gu: ["gu"],
  ta: ["ta"],
  te: ["te"],
  kn: ["kn"],
  ml: ["ml"],
  bn: ["bn-IN", "bn"],
  pa: ["pa"],
  or: ["or"],
  as: ["as", "bn"],
  ur: ["ur"],
  ne: ["ne", "hi"],
  kok: ["kok", "mr"],
  mai: ["mai", "hi"],
  doi: ["doi", "hi"],
  brx: ["brx", "hi"],
  sa: ["sa", "hi"],
  sd: ["sd"],
  ks: ["ks", "ur"],
  bho: ["bho", "hi"],
  raj: ["raj", "hi"],
  hne: ["hne", "hi"],
  bgc: ["bgc", "hi"],
  tcy: ["tcy", "kn"],
};
// what browsers' speech services take (Chrome and Android; Safari a part of these)
const HEARS: Record<string, string> = {
  en: "en-IN",
  "en-IN": "en-IN",
  hi: "hi-IN",
  mr: "mr-IN",
  gu: "gu-IN",
  ta: "ta-IN",
  te: "te-IN",
  kn: "kn-IN",
  ml: "ml-IN",
  bn: "bn-IN",
  "bn-IN": "bn-IN",
  pa: "pa-Guru-IN",
  ur: "ur-IN",
  ne: "ne-NP",
};

/** The best of the browser's voices for a language, or null: silence is better than Tamil read by an English voice. */
export function pickVoice<V extends { lang: string }>(lang: Lang, voices: readonly V[]): V | null {
  const tag = (v: V) => v.lang.replace("_", "-").toLowerCase();
  for (const want of OWN[lang] ?? []) {
    const w = want.toLowerCase();
    const hit = voices.find((v) => tag(v) === w || tag(v).startsWith(`${w}-`));
    if (hit) return hit;
  }
  return null;
}

/** The tag to give the browser's speech service for this language, or null when it has none. */
export function hearTag(lang: Lang): string | null {
  return (OWN[lang] ?? []).map((t) => HEARS[t]).find(Boolean) ?? null;
}

let audio: HTMLAudioElement | null = null;
let turn = 0;

export function hush() {
  turn++;
  audio?.pause();
  audio = null;
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

const SILENCE = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=";
let player: HTMLAudioElement | null = null;

/** Call from a tap. An iPhone speaks or plays only what a tap started, and an answer comes seconds after it: a silent
 * start now lets the same voice and the same player speak later. */
export function prime() {
  if (player) return;
  player = new Audio(SILENCE);
  player.play().catch(() => undefined);
  if ("speechSynthesis" in window) window.speechSynthesis.speak(new SpeechSynthesisUtterance(""));
}

async function voices(): Promise<SpeechSynthesisVoice[]> {
  if (!("speechSynthesis" in window)) return [];
  const now = window.speechSynthesis.getVoices();
  if (now.length) return now;
  await new Promise<void>((done) => {
    window.speechSynthesis.addEventListener("voiceschanged", () => done(), { once: true });
    setTimeout(done, 800); // some browsers never tell
  });
  return window.speechSynthesis.getVoices();
}

function play(url: string): Promise<boolean> {
  return new Promise((done) => {
    const a = player ?? new Audio();
    a.src = url;
    audio = a;
    a.onended = () => done(true);
    a.onpause = () => a.paused && done(true); // not the pause of what it played before
    a.onerror = () => done(false);
    a.play().catch(() => done(false));
  });
}

function utter(text: string, voice: SpeechSynthesisVoice): Promise<boolean> {
  return new Promise((done) => {
    const u = new SpeechSynthesisUtterance(text);
    u.voice = voice;
    u.lang = voice.lang;
    u.onend = () => done(true);
    u.onerror = (e) => done(e.error === "canceled" || e.error === "interrupted");
    window.speechSynthesis.speak(u);
  });
}

/** Read an answer aloud. False when nothing here can speak its language. Resolves when it is over or hushed. */
export async function speak(s: Say): Promise<boolean> {
  hush();
  const mine = turn;
  const file = `/api/agent/ask/voice/${s.id}.ogg`;
  if (s.sounds === "natural" && (await play(file))) return true;
  if (mine !== turn) return true;
  const v = pickVoice(s.lang, await voices());
  if (mine !== turn) return true;
  if (v) return utter(s.text, v);
  return s.sounds === "robotic" ? play(file) : false;
}

interface Recogniser {
  lang: string;
  interimResults: boolean;
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void;
  onerror: (e: { error: string }) => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
  abort: () => void;
}
type Maker = new () => Recogniser;
const maker = (): Maker | undefined => {
  const w = window as unknown as { SpeechRecognition?: Maker; webkitSpeechRecognition?: Maker };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
};
export const browserHears = (lang: Lang) => Boolean(maker()) && hearTag(lang) !== null;

/** Listen with the browser's speech service. `onEnd` gets the words, or an error code and no words. */
export function listen(
  lang: Lang,
  onWords: (soFar: string) => void,
  onEnd: (text: string, error: string | null) => void,
): { stop: () => void; abort: () => void } {
  const r = new (maker() as Maker)();
  let text = "";
  let error: string | null = null;
  r.lang = hearTag(lang) as string;
  r.interimResults = true;
  r.onresult = (e) => {
    text = Array.from({ length: e.results.length }, (_, i) => e.results[i][0].transcript).join(" ");
    onWords(text);
  };
  r.onerror = (e) => {
    error = e.error;
  };
  r.onend = () => onEnd(text.trim(), error);
  r.start();
  return { stop: () => r.stop(), abort: () => r.abort() };
}
