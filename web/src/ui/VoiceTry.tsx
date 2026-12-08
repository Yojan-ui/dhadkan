// Try a voice reply on the site: speak as the owner would ("haan, kal bulao"). The recording is heard by the same
// speech-to-text and rules as an owner's WhatsApp voice note (server/stt.py, server/voice_reply.py, POST
// /api/voice/try), and the screen shows what Dhadkan heard, what it understood and what it would say back.
// Nothing is sent. With the dry-run provider the same recording can also go in as the owner's reply.
import { useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { Mic, to16k } from "../screens/mic";
import { base64, wavFile } from "../screens/recorderCore";

const MAX_S = 15;

interface Understood {
  text: string;
  intent: string;
  when: string | null;
  heard_by?: string | null;
  tried?: { engine: string; error?: string }[];
  preview: { does: string; says: string | null };
}

const MEANS: Record<string, string> = {
  book: "call the mechanic",
  later: "not now",
  stop: "stop the machine",
  details: "details",
  claim: "warranty claim",
  question: "a question",
  sound: "describes a sound",
  unclear: "unclear",
  none: "nothing heard",
};
const WHEN: Record<string, string> = {
  today: "today",
  tomorrow: "tomorrow",
  day_after: "day after tomorrow",
};

async function decodeFile(f: File): Promise<Float32Array> {
  const ctx = new AudioContext();
  try {
    const buf = await ctx.decodeAudioData(await f.arrayBuffer());
    return to16k(buf.getChannelData(0).slice(), buf.sampleRate);
  } finally {
    void ctx.close();
  }
}

export function VoiceTry({ lang, factory, dryRun }: { lang: string; factory: string; dryRun: boolean }) {
  const mic = useRef<Mic | null>(null);
  const [secs, setSecs] = useState<number | null>(null); // recording: seconds so far
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const [wav, setWav] = useState<Uint8Array | null>(null);
  const [got, setGot] = useState<Understood | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);

  useEffect(() => () => mic.current?.stop(), []);
  useEffect(() => {
    if (secs === null) return;
    if (secs >= MAX_S) {
      void stop();
      return;
    }
    const t = setTimeout(() => setSecs((s) => (s === null ? null : s + 1)), 1000);
    return () => clearTimeout(t);
  });

  const hear = async (x: Float32Array) => {
    const w = wavFile(x);
    setWav(w);
    setBusy(true);
    try {
      const r = await fetch(`/api/voice/try?lang=${encodeURIComponent(lang)}`, {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: new Blob([w.slice()], { type: "audio/wav" }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail ?? r.statusText);
      setGot(j as Understood);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const start = async () => {
    setErr(null);
    setGot(null);
    setSent(null);
    try {
      mic.current = new Mic();
      await mic.current.start();
      setSecs(0);
    } catch {
      setErr("No microphone here (the browser needs localhost or https, and your permission).");
    }
  };
  const stop = async () => {
    const m = mic.current;
    setSecs(null);
    const x = m ? await m.take() : null;
    m?.stop();
    mic.current = null;
    if (x && x.length > 1600) await hear(x);
    else setErr("Too short: hold on for a second or two.");
  };
  const check = async () => {
    setErr(null);
    setSent(null);
    setWav(null);
    try {
      setGot(
        await get<Understood>(
          `/api/voice/understand?lang=${encodeURIComponent(lang)}&text=${encodeURIComponent(typed)}`,
        ),
      );
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const sendAsOwner = async () => {
    setErr(null);
    try {
      const body = wav ? { audio_b64: base64(wav), mime: "audio/wav" } : { text: typed };
      await post("/api/wa/simulate", { role: "owner", factory, ...body });
      setSent("Sent as the owner's reply: the thread and the planner trace show what Dhadkan did.");
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <details className="demo-curveballs voice-try">
      <summary className="small">
        <b>Try a voice reply</b>: speak as the owner (&ldquo;haan, kal bulao&rdquo;)
      </summary>
      <p className="small muted">
        Heard by the same speech-to-text and rules as a WhatsApp voice note. Nothing is sent.
      </p>
      <div className="row gap wrap">
        {secs === null ? (
          <button className="btn yes small" onClick={() => void start()} disabled={busy}>
            {busy ? "Listening…" : "● Record"}
          </button>
        ) : (
          <button className="btn small" onClick={() => void stop()}>
            ■ Stop ({MAX_S - secs} s)
          </button>
        )}
        <label
          className={`btn ghost small${busy ? " disabled" : ""}`}
          title="a voice note saved from WhatsApp"
        >
          Upload…
          <input
            type="file"
            accept="audio/*"
            hidden
            disabled={busy}
            onChange={async (e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              setErr(null);
              setSent(null);
              try {
                await hear(await decodeFile(f));
              } catch {
                setErr("This browser could not read that file.");
              }
            }}
          />
        </label>
      </div>
      <div className="row gap">
        <input
          className="input"
          placeholder="or type what the owner says"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && typed.trim() && void check()}
        />
        <button className="btn ghost small" disabled={!typed.trim()} onClick={() => void check()}>
          Check
        </button>
      </div>
      {got && (
        <div className="small voice-try-out">
          <div>
            Heard: <b>{got.text ? `“${got.text}”` : "nothing"}</b>
            {got.heard_by && <span className="mono tiny"> · {got.heard_by}</span>}
          </div>
          <div>
            Means: <b>{MEANS[got.intent] ?? got.intent}</b>
            {got.when && ` · ${WHEN[got.when] ?? got.when}`}
          </div>
          <div className="muted">Dhadkan: {got.preview.does}</div>
          {got.preview.says && <div className="voice-try-says">{got.preview.says}</div>}
          {!got.text && got.tried?.some((t) => t.error) && (
            <div className="muted tiny mono">
              {got.tried.map((t) => `${t.engine}: ${t.error ?? "no words"}`).join(" · ")}
            </div>
          )}
          {dryRun ? (
            <button className="btn ghost small" onClick={() => void sendAsOwner()}>
              Send as the owner&rsquo;s reply
            </button>
          ) : (
            <div className="muted">For the real loop, answer the alert on WhatsApp with a voice note.</div>
          )}
        </div>
      )}
      {sent && <p className="small muted">{sent}</p>}
      {err && <p className="small accent">{err}</p>}
    </details>
  );
}
