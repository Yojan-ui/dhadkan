// "Ask Dhadkan": a question in the owner's words, an answer with what it rests on (server/ask). It reads the machines
// and the repair notes and changes nothing: a paid step is still the yes/no on the machine's own card.
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, type Machine } from "../api";
import { LANG_GROUPS, LANGS, langInfo, type Lang } from "../langs";
import { saved } from "../saved";
import { AskMic } from "./AskMic";
import { hush, prime, speak, type Say } from "./speech";

interface Suggestion {
  id: string;
  text: string;
}
interface Answer {
  reply: string;
  lang: Lang;
  /** the language the reply is written in: the nearest one, where `lang` has no text for it yet */
  said_in: Lang;
  say: Say;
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
  /** nothing here can read this answer's language aloud */
  mute?: boolean;
}
export interface Chat {
  turns: Turn[];
  busy: boolean;
  /** the chosen language, or null: the language of each question */
  lang: Lang | null;
  setLang: (l: Lang | null) => void;
  /** read every answer aloud */
  voice: boolean;
  setVoice: (on: boolean) => void;
  speaking: number | null;
  listen: (t: Turn) => void;
  ask: (text: string, pick?: string) => void;
  retry: () => void;
}

const FIRST = [
  "Which machines need attention?",
  "Kaunsi machine pehle theek karaun?",
  "What can Dhadkan not do?",
];
const FIRST_MACHINE = ["Is it fine?", "Can I run it till Friday?", "Repair mein kitna kharcha aayega?"];

const dirOf = (l: Lang) => langInfo(l).dir ?? "ltr";
const isLang = (l: string | null | undefined): l is Lang => LANGS.includes(l as Lang);
/** Before anything was asked, a spoken question is most likely in the browser's own language. */
const browserLang = (): Lang => {
  const l = navigator.language.slice(0, 2);
  return isLang(l) ? l : "en";
};

/** The conversation. It lives in App, so closing the drawer does not lose it. `open`: the machine whose panel is open. */
export function useAsk(open: string | null): Chat {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [lang, pickLang] = useState<Lang | null>(() => {
    const l = saved("dhadkan-ask-lang");
    return isLang(l) ? l : null;
  });
  const [voice, pickVoice] = useState(() => saved("dhadkan-ask-voice") !== "off");
  const [speaking, setSpeaking] = useState<number | null>(null);
  const next = useRef(1);
  const busy = turns.some((t) => !t.a && !t.failed);

  const readOut = useCallback(async (id: number, say: Say) => {
    setSpeaking(id);
    const ok = await speak(say);
    setSpeaking((now) => (now === id ? null : now));
    if (!ok) setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, mute: true } : t)));
  }, []);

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
        lang: lang ?? last?.lang ?? null,
        say_in: lang,
        machine,
        topic,
        pick: turn.pick ?? null,
      })
        .then((a) => {
          set({ a, failed: false });
          if (voice) void readOut(turn.id, a.say);
        })
        .catch(() => set({ failed: true }));
    },
    [open, lang, voice, readOut],
  );

  return {
    turns,
    busy,
    lang,
    setLang: (l) => {
      saved("dhadkan-ask-lang", l ?? "");
      pickLang(l);
    },
    voice,
    setVoice: (on) => {
      saved("dhadkan-ask-voice", on ? "on" : "off");
      pickVoice(on);
      if (!on) hush();
    },
    speaking,
    listen: (t) => {
      if (speaking === t.id) hush();
      else if (t.a) void readOut(t.id, t.a.say);
    },
    ask: (text, pick) => {
      const q = text.trim().slice(0, 400);
      if (!q || busy) return;
      hush();
      if (voice) prime();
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
  mic,
}: {
  label: string;
  onAsk: (text: string) => void;
  disabled?: boolean;
  focus?: boolean;
  /** the language to listen in; without it there is no microphone */
  mic?: { lang: Lang; serverHears: boolean };
}) {
  const [text, setText] = useState("");
  const [trouble, setTrouble] = useState<string | null>(null);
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
        setTrouble(null);
        if (!focus) ref.current?.blur(); // a phone: put the keyboard away, the answer needs the room
      }}
    >
      {trouble && (
        <p className="tiny ask-trouble" role="alert">
          {trouble}
        </p>
      )}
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
        dir="auto"
      />
      {mic && (
        <AskMic
          key={mic.lang}
          lang={mic.lang}
          serverHears={mic.serverHears}
          disabled={disabled}
          onWords={setText}
          onDone={(q) => {
            setText("");
            onAsk(q);
          }}
          onError={(why) => {
            setText("");
            setTrouble(why);
          }}
        />
      )}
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
  const { turns, busy, lang } = chat;
  const [start, setStart] = useState<{ suggestions: Suggestion[]; hears: boolean } | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const last = turns.at(-1);
  useEffect(() => {
    if (turns.length) end.current?.scrollIntoView({ block: "nearest" });
  }, [turns]);
  useEffect(() => hush, []); // closing the drawer ends the reading
  const micLang = lang ?? last?.a?.lang ?? browserLang();
  const about = machine?.id ?? "";
  useEffect(() => {
    let on = true;
    get<{ suggestions: Suggestion[]; hears: boolean }>(
      `/api/agent/ask/start?lang=${micLang}${about && `&machine=${about}`}`,
    )
      .then((s) => on && setStart(s))
      .catch(() => undefined); // the panel works without them
    return () => {
      on = false;
    };
  }, [micLang, about]);
  const first: { id?: string; text: string }[] =
    (lang && start?.suggestions) || (machine ? FIRST_MACHINE : FIRST).map((text) => ({ text }));
  return (
    <div className="ask">
      <div className="ask-how">
        <select
          className="input"
          aria-label="Language of the answers"
          value={lang ?? ""}
          onChange={(e) => chat.setLang(isLang(e.target.value) ? e.target.value : null)}
        >
          <option value="">Answer in my question&rsquo;s language</option>
          {LANG_GROUPS.map(([group, langs]) => (
            <optgroup key={group} label={group}>
              {langs.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.label === l.native ? l.label : `${l.label} (${l.native})`}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <button
          className={`btn ghost ${chat.voice ? "on" : ""}`}
          aria-pressed={chat.voice}
          title="Read every answer aloud"
          onClick={() => chat.setVoice(!chat.voice)}
        >
          Voice {chat.voice ? "on" : "off"}
        </button>
      </div>
      <div className="ask-log" role="log" aria-live="polite" aria-busy={busy}>
        {!turns.length && (
          <div className="ask-empty">
            <p>
              Type or speak, in any of {LANGS.length} languages. Answers come from{" "}
              {machine ? `${machine.name}'s` : "the machines'"} readings and the repair notes. If I
              don&rsquo;t know, I say so.
            </p>
            <div className="ask-more">
              {first.map((q) => (
                <button
                  key={q.text}
                  className="btn"
                  dir={dirOf(lang ?? "en")}
                  onClick={() => chat.ask(q.text, q.id)}
                >
                  {q.text}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t) => (
          <article key={t.id} className="ask-turn">
            <p className="ask-q" dir="auto">
              {t.q}
            </p>
            {t.a ? (
              <div className={`ask-a ${t.a.known ? "" : "unknown"}`}>
                {t.a.read_as && t.a.read_as !== t.q && (
                  <p className="tiny ask-read">I read this as: {t.a.read_as}</p>
                )}
                <p dir={dirOf(t.a.said_in)} lang={t.a.said_in.replace("_latn", "-Latn")}>
                  {t.a.reply}
                </p>
                <div className="ask-foot">
                  {t.mute ? (
                    <p className="tiny ask-read">
                      No {langInfo(t.a.say.lang).label} voice on this device to read this aloud.
                    </p>
                  ) : (
                    <button className="btn ghost ask-listen" onClick={() => chat.listen(t)}>
                      {chat.speaking === t.id ? "Stop" : "Listen"}
                    </button>
                  )}
                  <Sources a={t.a} />
                </div>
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
                  <button
                    key={s.id}
                    className="btn"
                    dir={dirOf(t.a?.lang ?? "en")}
                    onClick={() => chat.ask(s.text, s.id)}
                  >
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
        mic={{ lang: micLang, serverHears: start?.hears ?? false }}
      />
    </div>
  );
}
