// "Ask Dhadkan": a question in the owner's words, an answer with what it rests on (server/ask). It reads the machines
// and the repair notes and changes nothing: a paid step is still the yes/no on the machine's own card.
import { useCallback, useEffect, useRef, useState } from "react";
import { post, type Machine } from "../api";

interface Suggestion {
  id: string;
  text: string;
}
interface Answer {
  reply: string;
  lang: string;
  known: boolean;
  topic: string;
  machine: string | null;
  /** how the question was understood, when that was not certain */
  read_as: string | null;
  sources: { label: string; quote: string; id: string }[];
  suggestions: Suggestion[];
}
interface Turn {
  id: number;
  q: string;
  pick?: string;
  a?: Answer;
  failed?: boolean;
}
export interface Chat {
  turns: Turn[];
  busy: boolean;
  ask: (text: string, pick?: string) => void;
  retry: () => void;
}

const FIRST = [
  "Which machines need attention?",
  "Kaunsi machine pehle theek karaun?",
  "What can Dhadkan not do?",
];
const FIRST_MACHINE = ["Is it fine?", "Can I run it till Friday?", "Repair mein kitna kharcha aayega?"];

/** The conversation. It lives in App, so closing the drawer does not lose it. `open`: the machine whose panel is open. */
export function useAsk(open: string | null): Chat {
  const [turns, setTurns] = useState<Turn[]>([]);
  const next = useRef(1);
  const busy = turns.some((t) => !t.a && !t.failed);

  const send = useCallback(
    (turn: Turn, before: Turn[]) => {
      const last = before.filter((t) => t.a).at(-1)?.a;
      // "it" is the machine just talked about; opening another machine's panel changes the subject
      const machine = open ?? last?.machine ?? null;
      const topic = last && last.machine === machine ? last.topic : null;
      const set = (part: Partial<Turn>) =>
        setTurns((ts) => ts.map((t) => (t.id === turn.id ? { ...t, ...part } : t)));
      post<Answer>("/api/agent/ask", {
        text: turn.q,
        lang: last?.lang ?? null,
        machine,
        topic,
        pick: turn.pick ?? null,
      })
        .then((a) => set({ a, failed: false }))
        .catch(() => set({ failed: true }));
    },
    [open],
  );

  return {
    turns,
    busy,
    ask: (text, pick) => {
      const q = text.trim().slice(0, 400);
      if (!q || busy) return;
      const turn = { id: next.current++, q, pick };
      setTurns((ts) => [...ts, turn]);
      send(turn, turns);
    },
    retry: () => {
      const t = turns.at(-1);
      if (!t?.failed || busy) return;
      setTurns((ts) => ts.map((x) => (x.id === t.id ? { ...x, failed: false } : x)));
      send(t, turns.slice(0, -1));
    },
  };
}

/** One line to type a question into. */
export function AskLine({
  label,
  onAsk,
  disabled = false,
  focus = false,
}: {
  label: string;
  onAsk: (text: string) => void;
  disabled?: boolean;
  focus?: boolean;
}) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (focus) ref.current?.focus();
  }, [focus]);
  return (
    <form
      className="ask-line"
      onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim() || disabled) return;
        onAsk(text);
        setText("");
      }}
    >
      <input
        ref={ref}
        className="input"
        value={text}
        maxLength={400}
        onChange={(e) => setText(e.target.value)}
        placeholder={label}
        aria-label={label}
        enterKeyHint="send"
        autoComplete="off"
      />
      <button className="btn" disabled={disabled || !text.trim()}>
        Ask
      </button>
    </form>
  );
}

function Sources({ a }: { a: Answer }) {
  if (!a.sources.length) return null;
  const names = [...new Set(a.sources.map((s) => s.label))];
  return (
    <details className="ask-from tiny">
      <summary>
        From: {names.slice(0, 2).join(", ")}
        {names.length > 2 ? ` and ${names.length - 2} more` : ""}
      </summary>
      <dl>
        {a.sources.map((s, i) => (
          <div key={i}>
            <dt>{s.label}</dt>
            <dd>{s.quote}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function AskPanel({
  chat,
  machine,
  nameOf,
  onOpen,
  focus,
}: {
  chat: Chat;
  machine: Machine | null;
  nameOf: (id: string) => string;
  onOpen: (id: string) => void;
  focus: boolean;
}) {
  const { turns, busy } = chat;
  const end = useRef<HTMLDivElement>(null);
  const last = turns.at(-1);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [turns]);
  return (
    <div className="ask">
      <div className="ask-log" role="log" aria-live="polite" aria-busy={busy}>
        {!turns.length && (
          <div className="ask-empty">
            <p>
              Ask in English, Hindi, Hinglish or Marathi. Answers come from{" "}
              {machine ? `${machine.name}'s` : "the machines'"} readings and the repair notes. If I
              don&rsquo;t know, I say so.
            </p>
            <div className="ask-more">
              {(machine ? FIRST_MACHINE : FIRST).map((q) => (
                <button key={q} className="btn" onClick={() => chat.ask(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t) => (
          <article key={t.id} className="ask-turn">
            <p className="ask-q">{t.q}</p>
            {t.a ? (
              <div className={`ask-a ${t.a.known ? "" : "unknown"}`}>
                {t.a.read_as && <p className="tiny ask-read">I read this as: {t.a.read_as}</p>}
                <p>{t.a.reply}</p>
                <Sources a={t.a} />
                {t === last && t.a.machine && t.a.known && t.a.machine !== machine?.id && (
                  <button className="btn ghost ask-open" onClick={() => onOpen(t.a?.machine as string)}>
                    Open {nameOf(t.a.machine)}
                  </button>
                )}
              </div>
            ) : t.failed ? (
              <div className="ask-a unknown">
                <p>I couldn&rsquo;t reach the server, so there is no answer yet.</p>
                {t === last && (
                  <button className="btn ghost ask-open" onClick={chat.retry}>
                    Try again
                  </button>
                )}
              </div>
            ) : (
              <p className="ask-a muted">Checking the readings and the notes…</p>
            )}
            {t === last && t.a && t.a.suggestions.length > 0 && (
              <div className="ask-more" aria-label="ask next">
                {t.a.suggestions.map((s) => (
                  <button key={s.id} className="btn" onClick={() => chat.ask(s.text, s.id)}>
                    {s.text}
                  </button>
                ))}
              </div>
            )}
          </article>
        ))}
        <div ref={end} />
      </div>
      <AskLine
        label={machine ? `Ask about ${machine.name}` : "Ask about any machine"}
        onAsk={(q) => chat.ask(q)}
        disabled={busy}
        focus={focus}
      />
    </div>
  );
}
