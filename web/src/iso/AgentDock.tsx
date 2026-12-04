// The agent's dock at the foot of the Digital Twin. Always visible: the story rail, the six steps the owner
// agent works in (observe -> diagnose -> plan -> ask owner -> act -> verify) for the machine that matters most
// now, each line from a tool result (GET /api/story, server/agent_story.py). Opened: the chat, in Hindi,
// Marathi, Gujarati, Tamil, Kannada, Telugu or English, with the tool steps the agent took.
import { useEffect, useRef, useState } from "react";
import { get, post, type State } from "../api";
import type { PlannerCase, PlannerTrace } from "../cc/data";
import { engineWord, rupees } from "../cc/trace";

export interface StoryStep {
  step: string;
  state: "done" | "now" | "waiting" | "todo";
  at: string | null;
  line: string | null;
  alert?: { status: string; severity: string | null; lang: string | null };
}
export interface Story {
  label: "DEMO" | "LIVE";
  clock: string | null;
  watched: { total: number; learning: number; ok: number };
  demo: { on: boolean; phase: string | null };
  machine: {
    id: string;
    name: string;
    name_local: string | null;
    factory: string;
    status: string;
    risk: number | null;
    rupees_at_risk: number | null;
    severity: string | null;
  } | null;
  steps: StoryStep[];
  now: string;
}

const STEP_WORD: Record<string, string> = {
  observe: "Observe",
  diagnose: "Diagnose",
  plan: "Plan",
  "ask owner": "Ask owner",
  act: "Act",
  verify: "Verify",
};
const STATUS_WORD: Record<string, string> = {
  alarm: "Alarm",
  early_match: "Early match",
  watch: "Watch",
};

function clock(iso: string | null) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d.getTime())
    ? iso
    : d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** The rail: six steps, the one the agent is on lit, the lines under it. Every word is the server's. */
function StoryRail({ s, onPick }: { s: Story | null; onPick: (id: string) => void }) {
  if (!s) return <div className="story dim small">loading the agent's story…</div>;
  const m = s.machine;
  const live = s.steps.find((x) => x.state === "now" || x.state === "waiting");
  return (
    <div className="story" aria-label="the agent's story">
      <div className="story-head">
        {m ? (
          <button className="story-machine" onClick={() => onPick(m.id)} title="show this machine">
            <i className={`st-${m.status}`} />
            <b>{m.name}</b>
            {m.name_local && <span lang="hi">{m.name_local}</span>}
            <small className="mono">
              {STATUS_WORD[m.status] ?? m.status}
              {m.rupees_at_risk ? ` · ${rupees(m.rupees_at_risk)} at risk` : ""}
            </small>
          </button>
        ) : (
          <span className="story-machine quiet">
            <i className="st-ok" />
            <b>All quiet</b>
            <small className="mono">
              {s.watched.ok} of {s.watched.total} normal
              {s.watched.learning ? ` · ${s.watched.learning} learning` : ""}
            </small>
          </span>
        )}
        <small className="mono dim">{s.label}</small>
      </div>
      <ol className="rail">
        {s.steps.map((st, i) => (
          <li key={st.step} className={`rs-${st.state}`} title={st.line ?? undefined}>
            <i>{st.state === "done" ? "✓" : i + 1}</i>
            <span>{STEP_WORD[st.step] ?? st.step}</span>
            {st.at && <small className="mono">{clock(st.at)}</small>}
          </li>
        ))}
      </ol>
      <p className="story-now">
        {live ? (
          <>
            <b>{STEP_WORD[live.step] ?? live.step}:</b> {live.line}
          </>
        ) : m ? (
          <>
            <b>{s.now}</b>
          </>
        ) : (
          <>
            {s.now}
            {s.demo.on && s.demo.phase ? ` · demo: ${s.demo.phase}` : ""}
          </>
        )}
      </p>
      {m && (
        <ul className="story-lines">
          {s.steps
            .filter((st) => st.state === "done" && st.line)
            .map((st) => (
              <li key={st.step}>
                <b>{STEP_WORD[st.step] ?? st.step}</b> {st.line}
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}

interface Step {
  step: string;
  tool: string;
  machine: string;
  summary: string;
}
interface Reply {
  reply: string;
  lang: string;
  engine: string;
  steps: Step[];
  heard?: string;
  fallback_reason?: string;
  case?: string | null;
  model?: string | null;
  cost_inr?: number;
  tokens?: number;
}
interface Turn {
  who: "owner" | "agent";
  text: string;
  meta?: Reply;
  trace?: PlannerCase;
}

// The planner's decisions for the reply's case: event -> tools -> approvals, tokens and rupees.
function CaseTrace({ c }: { c: PlannerCase }) {
  return (
    <ol className="timeline">
      <li className="dim">
        planner trace · {c.case} · {c.tokens.toLocaleString("en-IN")} tokens · {rupees(c.cost_inr)}
      </li>
      {c.steps.slice(-4).map((s) => (
        <li key={s.decision}>
          <b>{s.event.replace(/_/g, " ")}</b> {engineWord(s.engine, s.model)}
          {s.tools.length > 0 && <> → {s.tools.map((t) => t.tool + (t.ok ? "" : " (refused)")).join(", ")}</>}
          {s.outcome ? ` · ${s.outcome}` : ""}
        </li>
      ))}
      {c.approvals.length > 0 && (
        <li className="dim">
          {c.approvals
            .map((a) => `${a.kind}: ${a.status}${a.decided_by ? ` (${a.decided_by})` : ""}`)
            .join(" · ")}
        </li>
      )}
    </ol>
  );
}

const EXAMPLES = ["Loom 1 ki awaaz kyun badal gayi?", "लूम 1 की आवाज़ क्यों बदल गई?", "லூம் 1 ஒலி ஏன் மாறியது?"];

export function AgentDock({
  factory,
  state,
  onPick,
}: {
  factory: string;
  state: State;
  onPick: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [story, setStory] = useState<Story | null>(null);
  const tick = state.tick;
  useEffect(() => {
    let on = true;
    get<Story>("/api/story")
      .then((x) => on && setStory(x))
      .catch(() => undefined); // the rail keeps its last story; the chat still works
    return () => {
      on = false;
    };
  }, [tick, state.version]);
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const chunks = useRef<Blob[]>([]);

  const send = async (q: string) => {
    if (!q.trim()) return;
    setTurns((t) => [...t, { who: "owner", text: q }]);
    setText("");
    setBusy(true);
    setErr(null);
    try {
      const r = await post<Reply>("/api/agent/chat", { text: q, factory });
      let trace: PlannerCase | undefined;
      if (r.case) {
        try {
          const t = await get<PlannerTrace>(`/api/agent/trace?case=${encodeURIComponent(r.case)}`);
          trace = t.cases[0];
        } catch {
          trace = undefined; // the reply still shows; the trace is extra
        }
      }
      setTurns((t) => [...t, { who: "agent", text: r.reply, meta: r, trace }]);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const voice = async () => {
    if (rec) {
      rec.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const r = new MediaRecorder(stream);
      chunks.current = [];
      r.ondataavailable = (e) => chunks.current.push(e.data);
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRec(null);
        setBusy(true);
        try {
          const blob = new Blob(chunks.current, { type: r.mimeType });
          const res = await fetch(`/api/agent/voice?factory=${factory}`, { method: "POST", body: blob });
          if (!res.ok) throw new Error(`voice note: ${res.status}`);
          const out: Reply = await res.json();
          setTurns((t) => [
            ...t,
            { who: "owner", text: `(voice) ${out.heard ?? ""}` },
            { who: "agent", text: out.reply, meta: out },
          ]);
        } catch (e) {
          setErr((e as Error).message);
        } finally {
          setBusy(false);
        }
      };
      r.start();
      setRec(r);
    } catch {
      setErr("Microphone not available in this browser.");
    }
  };

  return (
    <section className={`dock ${open ? "open" : ""}`} aria-label="agent chat">
      <header onClick={() => setOpen(!open)}>
        <span>Agent</span>
        <small>{open ? "hide the chat" : "ask the agent · tap to open the chat"}</small>
      </header>
      <StoryRail s={story} onPick={onPick} />
      {open && (
        <>
          <div className="turns">
            {turns.length === 0 && (
              <div className="dim small">
                Ask in your language, for example:{" "}
                {EXAMPLES.map((e) => (
                  <button key={e} className="ex" onClick={() => void send(e)}>
                    {e}
                  </button>
                ))}
              </div>
            )}
            {turns.map((t, i) => (
              <div key={i} className={`turn ${t.who}`}>
                <p>{t.text}</p>
                {t.meta && (
                  <ol className="timeline">
                    {t.meta.steps.map((s, k) => (
                      <li key={k}>
                        <b>{s.step}</b> <code>{s.tool}</code> {s.summary}
                      </li>
                    ))}
                    <li className="dim">
                      {t.meta.engine.startsWith("granite")
                        ? `Granite ${t.meta.model ?? ""} (local) · ${(t.meta.tokens ?? 0).toLocaleString("en-IN")} tokens · ${rupees(t.meta.cost_inr ?? 0)}`
                        : "rules (offline / no local LLM)"}{" "}
                      · {t.meta.lang}
                      {t.meta.fallback_reason ? ` · fallback: ${t.meta.fallback_reason}` : ""}
                    </li>
                  </ol>
                )}
                {t.trace && <CaseTrace c={t.trace} />}
              </div>
            ))}
          </div>
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              void send(text);
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Loom 1 ki awaaz kyun badal gayi?"
              aria-label="message to the agent"
            />
            <button
              type="button"
              className={rec ? "rec" : ""}
              onClick={() => void voice()}
              aria-label="voice note"
            >
              {rec ? "Stop" : "Voice"}
            </button>
            <button type="submit" disabled={busy}>
              {busy ? "…" : "Send"}
            </button>
          </form>
          {err && <p className="err small">{err}</p>}
        </>
      )}
    </section>
  );
}
