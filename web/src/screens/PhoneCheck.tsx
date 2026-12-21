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
  type Verdict,
} from "./usePhoneCheck";
import "./phone.css";

const nameOf = (m: PhoneMachine | undefined, lang: Lang) =>
  m ? (lang === "hi" && m.name_local ? m.name_local : m.name) : "";

function Verdict({ r, lang }: { r: CheckOut; lang: Lang }) {
  const v = lang === "hi" ? r.verdict_hi : r.verdict;
  const head =
    v.kind === "off"
      ? lang === "hi"
        ? "आवाज़ गड़बड़"
        : "Sounds off"
      : v.kind === "normal"
        ? lang === "hi"
          ? "आवाज़ सामान्य"
          : "Sounds normal"
        : v.kind === "confirm"
          ? lang === "hi"
            ? "अभी पक्का नहीं: एक बार फिर जाँचें"
            : "Not sure yet: check once more"
          : lang === "hi"
            ? "सामान्य आवाज़ सीख रहे हैं"
            : "Learning its normal sound";
  return (
    <div
      className={`ph-verdict ${v.kind === "off" ? "flag" : v.kind === "confirm" ? "unsure" : ""}`}
      aria-live="polite"
    >
      <b className="ph-head">{head}</b>
      <span>{v.text}</span>
      {v.why && <Why why={v.why} lang={lang} />}
      {r.whatsapp && (
        <small className="ph-muted">
          {r.whatsapp.status === "queued" || r.whatsapp.status === "sent"
            ? `${p("sentWa", lang)} ${r.whatsapp.to} (${r.whatsapp.lang})`
            : r.whatsapp.status === "dry_run"
              ? p("waDry", lang)
              : r.whatsapp.status === "no_contact"
                ? p("waNoContact", lang)
                : `${p("waStatus", lang)}: ${r.whatsapp.status}`}
        </small>
      )}
    </div>
  );
}

const khz = (x: number) => (x >= 1000 ? `${(x / 1000).toFixed(1)} kHz` : `${x} Hz`);

/** Why the verdict: what changed in the sound, the detector against this machine's normal, the classifier. */
function Why({ why, lang }: { why: NonNullable<Verdict["why"]>; lang: Lang }) {
  const ch = why.change;
  const c = why.classifier;
  return (
    <ul className="ph-why">
      {ch && (
        <li>
          <b>{p("whySound", lang)}</b> {ch.word} ({khz(ch.lo_hz)}–{khz(ch.hi_hz)})
          {ch.db !== null ? ` ${ch.db > 0 ? "+" : ""}${ch.db.toFixed(0)} dB` : ""} {p("vsNormal", lang)} ·{" "}
          {ch.hint}
        </li>
      )}
      <li>
        <b>{p("whyDetector", lang)}</b> {why.risk < 100 ? why.risk.toFixed(2) : ">100"} {p("score", lang)}
      </li>
      {c && (
        <li>
          <b>{p("whyClassifier", lang)}</b>{" "}
          {c.says === "faulty" ? p("clfFaulty", lang) : p("clfHealthy", lang)} {Math.round(c.p_faulty * 100)}%
          ({c.confidence})
        </li>
      )}
    </ul>
  );
}

/** The check itself: shared by /record, the fan trial and the app's "Record with phone" panel. */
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
      <label className={`ph-upload ${c.busy !== "idle" ? "off" : ""}`}>
        <span>{p("upload", lang)}</span>
        <input
          type="file"
          accept="audio/*,.m4a,.mp3,.wav,.ogg,.opus,.aac,.webm"
          disabled={c.busy !== "idle"}
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void c.upload(f).then((r) => r && onDone?.(r));
          }}
        />
      </label>
      <p className="ph-muted small">{p("uploadHint", lang)}</p>
      {c.problem && <p className="ph-warn">{p(c.problem, lang)}</p>}
      {c.error && <p className="ph-warn">{c.error}</p>}
      {c.result && <Verdict r={c.result} lang={lang} />}
      {c.result?.other_phone && <p className="ph-muted">{p("otherPhone", lang)}</p>}
      {motion?.available && (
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
