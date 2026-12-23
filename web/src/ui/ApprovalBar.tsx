// The owner's yes/no: a card in the machine panel (desktop) or a slim bar (phone). Text is the template the agent drafted in the
// owner's language; the English line under it is the same template in English.
// Approving books the visit; nothing here can touch a machine.
import { useState } from "react";
import { AnimatePresence, m as anim } from "framer-motion";
import { post, type Factory, type Machine, type Message, type Route } from "../api";
import { LANG_LIST } from "../langs";
import { fmtClock } from "../theme";

const WORDS: Record<string, [string, string, string, string]> = {
  hi: ["हाँ", "Haan", "ना", "Nahi"],
  mr: ["हो", "Ho", "नाही", "Nahi"],
  en: ["Yes", "", "No", ""],
};
/** Sends the owner's word. While it is on its way (seconds, on a small server) and when it fails, the card says so. */
function useAnswer(msg: Message | undefined) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const answer = async (word: string) => {
    if (!msg) return;
    setBusy(true);
    setFailed(null);
    try {
      await post("/api/reply", { message_id: msg.id, reply: word });
    } catch (e) {
      setFailed(e instanceof Error ? e.message : "no answer from the server");
    } finally {
      setBusy(false);
    }
  };
  return { busy, answer, said: busy ? "Sending the answer…" : failed && `Not sent: ${failed}` };
}
const LANG = Object.fromEntries(LANG_LIST.map((l) => [l.code, l.label])) as Record<string, string>;

export function ApprovalBar({
  messages,
  factories,
  machines,
  route,
  reduced,
  compact = false,
}: {
  messages: Message[];
  factories: Factory[];
  machines: Machine[];
  route: Route | null;
  reduced: boolean;
  /** phone: two lines and the yes/no buttons; tap the message for the rest */
  compact?: boolean;
}) {
  // registry matches first: that owner has no alarm yet and most to gain from an early visit
  const hot = (m: Message) => (machines.find((x) => x.id === m.machine)?.status === "early_match" ? 0 : 1);
  const open = messages.filter((m) => m.approved === null).sort((a, b) => hot(a) - hot(b) || a.id - b.id);
  const last = [...messages].reverse().find((m) => m.approved !== null);
  const [shown, setShown] = useState(0);
  const [folded, setFolded] = useState(true);
  const msg = open[Math.min(shown, open.length - 1)];
  const { busy, answer, said } = useAnswer(msg);

  const f = msg && factories.find((x) => x.id === msg.factory);
  const mc = msg && machines.find((x) => x.id === msg.machine);
  const leg = msg && route?.legs.find((l) => l.machine === msg.machine);
  const w = WORDS[msg?.language ?? "en"] ?? WORDS.en;

  return (
    <AnimatePresence>
      {msg ? (
        <anim.div
          key={msg.id}
          className={`approval ${compact && folded ? "folded" : ""}`}
          role="region"
          aria-label="owner approval"
          initial={reduced ? false : { y: 60, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={reduced ? undefined : { y: 60, opacity: 0 }}
          transition={{ duration: 0.25, ease: "easeOut" }}
        >
          <div className="who small muted">
            <span className="mono">
              Visit request · {f?.owner} · {LANG[msg.language] ?? msg.language}
            </span>
            {open.length > 1 && (
              <span className="mono">
                {" "}
                · {Math.min(shown, open.length - 1) + 1} of {open.length}
              </span>
            )}
            {mc && (
              <span className="mono">
                {" "}
                · {mc.name}
                {leg && !leg.passed && `, visit ${fmtClock(leg.arrive)}`}
              </span>
            )}
          </div>
          {compact ? (
            <button
              className="msg msg-fold"
              lang={msg.language}
              aria-expanded={!folded}
              onClick={() => setFolded(!folded)}
            >
              {msg.body}
            </button>
          ) : (
            <div className="msg" lang={msg.language}>
              {msg.body}
            </div>
          )}
          {msg.text_en && msg.language !== "en" && <div className="gloss small muted">{msg.text_en}</div>}
          <div className="answers">
            <button className="btn yes" disabled={busy} onClick={() => answer(w[0])}>
              {w[0]}
              {w[1] && <small>{w[1]}</small>}
            </button>
            <button className="btn ghost" disabled={busy} onClick={() => answer(w[2])}>
              {w[2]}
              {w[3] && <small>{w[3]}</small>}
            </button>
            {open.length > 1 && (
              <button className="btn ghost" onClick={() => setShown((shown + 1) % open.length)}>
                Next message
              </button>
            )}
          </div>
          {said ? (
            <div className="small muted">{said}</div>
          ) : (
            msg.reply && <div className="small muted">Reply "{msg.reply}" was unclear; asking again.</div>
          )}
        </anim.div>
      ) : last ? (
        <anim.div
          key={`done-${last.id}`}
          className="approval done"
          initial={reduced ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
        >
          <span className="small mono muted">
            {factories.find((x) => x.id === last.factory)?.owner} replied "{last.reply}" ·{" "}
            {last.approved ? `visit booked (${last.visit_day})` : "no visit"} ·{" "}
            {machines.find((x) => x.id === last.machine)?.name ?? last.machine}
          </span>
        </anim.div>
      ) : null}
    </AnimatePresence>
  );
}

/** The owner's message about one machine, inside its detail panel: the open question, or the answer. */
export function ApprovalCard({
  machine,
  messages,
  factories,
  route,
}: {
  machine: Machine;
  messages: Message[];
  factories: Factory[];
  route: Route | null;
}) {
  const mine = messages.filter((x) => x.machine === machine.id);
  const msg = mine.find((x) => x.approved === null);
  const last = [...mine].reverse().find((x) => x.approved !== null);
  const { busy, answer, said } = useAnswer(msg);
  if (!msg && !last) return null;
  const f = factories.find((x) => x.id === machine.factory);
  const leg = route?.legs.find((l) => l.machine === machine.id);
  if (!msg && last)
    return (
      <p className="small mono muted ac-done">
        {f?.owner} replied &ldquo;{last.reply}&rdquo; ·{" "}
        {last.approved ? `visit booked${leg && !leg.passed ? `, ${fmtClock(leg.arrive)}` : ""}` : "no visit"}
      </p>
    );
  if (!msg) return null;
  const w = WORDS[msg.language] ?? WORDS.en;
  return (
    <section className="ac" role="region" aria-label="owner approval">
      <div className="small muted mono">
        Visit request to {f?.owner} · {LANG[msg.language] ?? msg.language}
        {leg && !leg.passed && ` · visit ${fmtClock(leg.arrive)}`}
      </div>
      <p className="ac-msg" lang={msg.language}>
        {msg.body}
      </p>
      {msg.text_en && msg.language !== "en" && <p className="small muted ac-gloss">{msg.text_en}</p>}
      <div className="row gap">
        <button className="btn yes" disabled={busy} onClick={() => answer(w[0])}>
          {w[0]}
          {w[1] && <small>{w[1]}</small>}
        </button>
        <button className="btn ghost" disabled={busy} onClick={() => answer(w[2])}>
          {w[2]}
          {w[3] && <small>{w[3]}</small>}
        </button>
      </div>
      {msg.reply && <p className="small muted">Reply &ldquo;{msg.reply}&rdquo; was unclear; asking again.</p>}
      <p className="small muted">
        {said ||
          "These buttons stand in for the owner’s answer. On WhatsApp the same booking is a reply of 1."}
      </p>
    </section>
  );
}
