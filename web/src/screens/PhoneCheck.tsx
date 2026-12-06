// The owner's phone as the sensor (/record, a PWA): pick the machine (or arrive from its sticker), put the phone
// on the motor, 10 seconds. The first 3 checks are that machine's normal; after that each check is scored
// against it (server/phone.py). Black, one column; orange only for a status that needs attention.
import { useEffect, useMemo, useState } from "react";
import { p, stickerToken, type Lang, type Trial } from "./phoneCore";
import {
  rememberToken,
  useMachines,
  usePhoneCheck,
  usePwa,
  type CheckOut,
  type PhoneMachine,
} from "./usePhoneCheck";
import "./phone.css";

const nameOf = (m: PhoneMachine | undefined, lang: Lang) =>
  m ? (lang === "hi" && m.name_local ? m.name_local : m.name) : "";

function Verdict({ r, lang }: { r: CheckOut; lang: Lang }) {
  if (r.risk === null) {
    const left = Math.max(0, r.checks.target - r.checks.done);
    return <p className="ph-verdict">{left > 0 ? `${p("saved", lang)} ${left}` : p("learned", lang)}</p>;
  }
  return (
    <div className={`ph-verdict ${r.flagged ? "flag" : ""}`}>
      <b className="ph-score">
        {Math.max(0, r.risk).toFixed(2)} <small>{p("score", lang)}</small>
      </b>
      <span>{r.flagged ? p("flag", lang) : p("ok", lang)}</span>
    </div>
  );
}

/** The check itself: shared by /record and the fan trial. */
export function CheckPanel({
  machine,
  lang,
  trial,
  onDone,
}: {
  machine: string;
  lang: Lang;
  trial?: Trial;
  onDone?: (r: CheckOut) => void;
}) {
  const c = usePhoneCheck(machine);
  const st = c.result ?? c.state;
  const learning = st?.phone ? st.state === "learning" : true;
  const motion = c.result?.check.motion;
  return (
    <section className="ph-card">
      <p className="ph-status">
        {learning
          ? `${p("learning", lang)}: ${p("check", lang)} ${Math.min((st?.checks.done ?? 0) + 1, st?.checks.target ?? 3)} ${p("of", lang)} ${st?.checks.target ?? 3}`
          : p("learned", lang)}
      </p>
      <p className="ph-place">{c.busy === "listening" ? p("listening", lang) : p("place", lang)}</p>
      <button
        className={`ph-go ${c.busy !== "idle" ? "on" : ""}`}
        disabled={c.busy !== "idle"}
        onClick={() => void c.run(trial).then((r) => r && onDone?.(r))}
      >
        {c.busy === "listening" ? `${c.left}` : c.busy === "sending" ? "…" : p("start", lang)}
      </button>
      <div className="ph-meter" aria-label="microphone level">
        <i style={{ width: `${Math.round(c.bar * 100)}%` }} />
      </div>
      {c.problem && <p className="ph-warn">{p(c.problem, lang)}</p>}
      {c.error && <p className="ph-warn">{c.error}</p>}
      {c.result && <Verdict r={c.result} lang={lang} />}
      {c.result?.other_phone && <p className="ph-muted">{p("otherPhone", lang)}</p>}
      {motion && (
        <p className="ph-muted">
          {motion.available
            ? `${p("still", lang)} · ${motion.rate_hz ?? "?"} Hz ${p("accel", lang)}`
            : p("noMotion", lang)}
        </p>
      )}
      {c.queued > 0 && (
        <p className="ph-warn">
          {c.queued} {p("queued", lang)}
        </p>
      )}
    </section>
  );
}

export function PhoneCheckScreen() {
  usePwa();
  const q = useMemo(() => new URLSearchParams(window.location.search), []);
  const [lang, setLang] = useState<Lang>(() => (navigator.language.startsWith("hi") ? "hi" : "en"));
  const [machine, setMachine] = useState<string>(q.get("m") ?? "");
  const { list, error } = useMachines();

  useEffect(() => {
    const t = stickerToken(window.location.hash);
    const m = q.get("m");
    if (t && m) {
      rememberToken(m, t); // kept on this phone so later and offline checks can sign
      history.replaceState(null, "", `${window.location.pathname}?m=${encodeURIComponent(m)}`); // token off the screen
    }
  }, [q]);

  const m = list.find((x) => x.id === machine);
  return (
    <main className="ph" lang={lang}>
      <header className="ph-top">
        <b>{p("title", lang)}</b>
        <span className="ph-badge">{p("badge", lang)}</span>
        <button className="ph-lang" onClick={() => setLang(lang === "en" ? "hi" : "en")}>
          {lang === "en" ? "हिंदी" : "English"}
        </button>
      </header>
      {!window.isSecureContext && <p className="ph-warn">{p("needHttps", lang)}</p>}
      {error && <p className="ph-warn">{error}</p>}
      <section className="ph-card">
        <label className="ph-muted">{p("machine", lang)}</label>
        {q.get("m") && m ? (
          <b className="ph-name">{nameOf(m, lang)}</b>
        ) : (
          <select value={machine} onChange={(e) => setMachine(e.target.value)}>
            <option value="">{p("pick", lang)}</option>
            {list.map((x) => (
              <option key={x.id} value={x.id} disabled={x.recorder}>
                {nameOf(x, lang)} ({x.id}){x.phone ? " · LIVE (phone)" : ""}
              </option>
            ))}
          </select>
        )}
      </section>
      {machine && <CheckPanel key={machine} machine={machine} lang={lang} />}
    </main>
  );
}
