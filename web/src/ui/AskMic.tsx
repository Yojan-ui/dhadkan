// The microphone of "Ask Dhadkan": press, ask in your own voice, press again. A server with speech-to-text hears the
// recording itself (POST /api/voice/try, nothing is kept); elsewhere the browser's speech service does.
import { useEffect, useRef, useState } from "react";
import { langInfo, type Lang } from "../langs";
import { Mic, to16k } from "../screens/mic";
import { wavFile } from "../screens/recorderCore";
import { browserHears, hush, listen } from "./speech";

const MAX_S = 20;
const WHY: Record<string, string> = {
  "not-allowed": "The microphone is blocked. Allow it for this page and press again.",
  "service-not-allowed": "This browser has no speech service. Please type your question.",
  "audio-capture": "I found no microphone here. Please type your question.",
  network: "The browser's speech service can't be reached. Please type your question.",
};

type State = "idle" | "listening" | "reading";

export function AskMic({
  lang,
  serverHears,
  disabled,
  onWords,
  onDone,
  onError,
}: {
  lang: Lang;
  serverHears: boolean;
  disabled: boolean;
  onWords: (soFar: string) => void;
  onDone: (text: string) => void;
  onError: (why: string | null) => void;
}) {
  const [state, setState] = useState<State>("idle");
  const [deaf, setDeaf] = useState(false);
  const here = serverHears && !deaf;
  const live = useRef<{ stop: () => void; abort: () => void } | null>(null);
  useEffect(() => () => live.current?.abort(), []);

  const name = langInfo(lang).label.split(" (")[0]; // Hindi is spoken the same in either script
  const nothing = `I heard no words in ${name}. Press the microphone and try again, or type.`;

  const done = (text: string, error: string | null) => {
    live.current = null;
    setState("idle");
    if (text) onDone(text);
    else if (error !== "aborted") onError((error && WHY[error]) ?? nothing);
  };

  const record = async () => {
    const mic = new Mic();
    let over = false;
    const finish = async (keep: boolean) => {
      if (over) return;
      over = true;
      clearTimeout(limit);
      const x = keep ? await mic.take() : null;
      mic.stop();
      if (!keep) return;
      if (!x || x.length < 8000) return done("", null);
      setState("reading");
      try {
        const r = await fetch(`/api/voice/try?lang=${lang}`, {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: new Blob([wavFile(await to16k(x, 16000)).slice()], { type: "audio/wav" }),
        });
        const j = (await r.json().catch(() => ({}))) as {
          text?: string;
          detail?: string;
          tried?: { error?: string }[];
        };
        if (r.ok && !j.text && j.tried?.every((t) => t.error) && browserHears(lang)) {
          setDeaf(true); // its speech-to-text did not load
          done("", "aborted");
          onError("This server can't hear right now. Press again and your browser will listen instead.");
        } else if (r.ok) done(j.text ?? "", null);
        else {
          done("", "aborted");
          onError(j.detail ?? "I couldn't reach the server. Please type your question.");
        }
      } catch {
        done("", "aborted");
        onError("I couldn't reach the server. Please type your question.");
      }
    };
    const limit = setTimeout(() => void finish(true), MAX_S * 1000);
    live.current = { stop: () => void finish(true), abort: () => void finish(false) };
    try {
      await mic.start();
    } catch {
      clearTimeout(limit);
      over = true;
      done("", "not-allowed");
    }
  };

  const press = () => {
    if (state === "listening") return live.current?.stop();
    onError(null);
    hush(); // it must not hear its own voice
    setState("listening");
    if (here) return void record();
    try {
      live.current = listen(lang, onWords, done);
    } catch {
      done("", "service-not-allowed");
    }
  };

  if (!serverHears && !browserHears(lang)) return null;
  const label = state === "listening" ? "Stop and ask" : `Ask by voice in ${name}`;
  return (
    <button
      type="button"
      className={`btn ghost ask-mic ${state}`}
      aria-label={label}
      aria-pressed={state === "listening"}
      title={here ? `${label}. Heard on this server.` : `${label}. Heard by your browser's speech service.`}
      disabled={disabled || state === "reading"}
      onClick={press}
    >
      {state === "listening" ? (
        "Stop"
      ) : (
        <svg
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          aria-hidden
        >
          <rect x="5.75" y="1.5" width="4.5" height="8" rx="2.25" />
          <path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2" strokeLinecap="round" />
        </svg>
      )}
    </button>
  );
}
