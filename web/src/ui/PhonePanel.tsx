// "Record with phone", inside the app: pick the machine, record 10 s (or upload a recording) right here, and read
// what the check found and why (server/phone.py). The QR opens this same panel inside the whole app on a phone
// (through the https tunnel: phones only give a page the microphone over https). Who hears the verdict on
// WhatsApp, and in which language, is set below; the latest checks of the machine show as they arrive.
import { useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { LANG_GROUPS } from "../langs";
import { CheckPanel } from "../screens/PhoneCheck";
import { stickerToken, type Lang } from "../screens/phoneCore";
import { postSigned, rememberToken } from "../screens/usePhoneCheck";
import "../screens/phone.css";

interface LinkOut {
  public: string | null;
  https: boolean;
  local: string;
  machine: string | null;
  url: string | null;
  qr_svg: string | null;
  how: string | null;
  alert: { to: string | null; lang: string | null; set_here: boolean };
  site_public?: boolean; // the public website: verdict on screen only, WhatsApp runs on the owner's computer
  machines: {
    id: string;
    name: string;
    factory: string;
    phone: boolean;
    state?: string;
    checks: { done: number; target: number };
  }[];
}
interface Check {
  id: number;
  ts: number;
  risk: number | null;
  flagged: boolean;
  state: string | null;
}
interface ChecksOut {
  checks: Check[];
  verdict?: { kind: string; text: string } | null;
  health?: { status: string | null; urgency?: string | null } | null;
}
const HEALTH: Record<string, string> = {
  // server/health.py STATUS_FOR, in plain words
  normal: "healthy",
  watch: "watch it",
  inspect: "get it inspected",
  repair_soon: "repair soon",
  urgent: "urgent: get it checked today",
  learning: "learning its normal sound",
};

const ago = (ts: number) => {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
};

function fromUrl(): string | null {
  const q = new URLSearchParams(window.location.search);
  const m = q.get("rm");
  const t = stickerToken(window.location.hash);
  if (m && t) {
    rememberToken(m, t); // this phone can sign its checks for that machine from now on
    history.replaceState(null, "", `${window.location.pathname}${window.location.search}`); // token off the screen
  }
  return m;
}

export function PhonePanel({ phone }: { phone: boolean }) {
  const [machine, setMachine] = useState<string | null>(fromUrl);
  const [lang] = useState<Lang>(() => (navigator.language.startsWith("hi") ? "hi" : "en"));
  const [data, setData] = useState<LinkOut | null>(null);
  const [checks, setChecks] = useState<ChecksOut | null>(null);
  const [to, setTo] = useState("");
  const [wlang, setWlang] = useState("hi");
  const [saved, setSaved] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [auto, setAuto] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let on = true;
    const load = () =>
      get<LinkOut>(`/api/phone/link${machine ? `?machine=${encodeURIComponent(machine)}` : ""}`)
        .then((d) => {
          if (!on) return;
          setData(d);
          setErr(null);
        })
        .catch((e) => on && setErr(String((e as Error).message)));
    void load();
    const id = setInterval(load, 15000); // the tunnel may come up while the panel is open
    return () => {
      on = false;
      clearInterval(id);
    };
  }, [machine]);

  const seeded = useRef(false);
  useEffect(() => {
    if (!data || seeded.current) return; // once, from the server's answer; typing afterwards is the user's
    seeded.current = true;
    setTo((data.alert.to ?? "").replace(/^whatsapp:/, ""));
    if (data.alert.lang) setWlang(data.alert.lang);
    setAuto(data.alert.set_here);
  }, [data]);

  const mid = machine ?? data?.machine ?? null;
  useEffect(() => {
    if (!mid) return;
    let on = true;
    const load = () =>
      get<ChecksOut>(`/api/phone/checks/${encodeURIComponent(mid)}?last=3`)
        .then((c) => on && setChecks(c))
        .catch(() => undefined);
    void load();
    const id = setInterval(load, 3000);
    return () => {
      on = false;
      clearInterval(id);
    };
  }, [mid]);

  const send = async () => {
    if (!mid) return;
    setErr(null);
    setSaved(null);
    setSending(true);
    try {
      const r = await postSigned<{
        sent: {
          to: string;
          status: string;
          media?: string[];
          voice?: boolean;
          buttons?: string[] | null;
        } | null;
      }>("/api/phone/send", mid, {
        machine: mid,
        to: to.trim(),
        lang: wlang,
      });
      const s = r.sent;
      const st = s?.status;
      const parts = [
        "the alert",
        ...(s?.media?.length ? ["the before/now sound", "the sound picture"] : []),
        ...(s?.voice ? ["a voice note"] : []),
        ...(s?.buttons?.length ? ["reply 1 to book a mechanic"] : []),
      ].join(", ");
      setSaved(
        st === "sent" || st === "queued"
          ? `Sent to ${s?.to}: ${parts}.`
          : st === "dry_run"
            ? `Written but not sent (${parts}): WhatsApp is not connected on this computer (make wa-web).`
            : `Not sent: ${st ?? "no reply from WhatsApp"}`,
      );
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSending(false);
    }
  };
  const setAutoSend = async (on: boolean) => {
    setErr(null);
    try {
      await post("/api/phone/alert-to", { to: on ? to.trim() || null : null, lang: wlang });
      setAuto(on && !!to.trim());
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const m = data?.machines.find((x) => x.id === mid);
  const qr =
    data?.url && data.qr_svg ? (
      <div className="phone-qr">
        <div className="qr" dangerouslySetInnerHTML={{ __html: data.qr_svg }} />
        <div className="small">
          <b>Scan with the phone&rsquo;s camera</b>
          <ol>
            <li>
              The whole app opens on the phone, on this panel
              {data.url.includes("ngrok") ? " (ngrok may ask once: tap \u201cVisit Site\u201d)." : "."}
            </li>
            <li>
              Place the phone on the machine and tap &ldquo;Check (10 seconds)&rdquo;, or upload a recording.
            </li>
            <li>Allow the microphone when asked.</li>
          </ol>
          <a className="mono tiny break" href={data.url} target="_blank" rel="noreferrer">
            {data.url.split("#")[0]}
          </a>
        </div>
      </div>
    ) : (
      <p className="small accent">
        No https link yet, so a phone can&rsquo;t use its microphone. Start the tunnel on this computer:{" "}
        <span className="mono">make tunnel</span> (Windows: <span className="mono">.\dev.ps1 tunnel</span>).
        This panel picks it up by itself.
      </p>
    );
  return (
    <div className="demo phone-panel">
      <p className="small">
        Place the phone on the machine (or hold it still close to the motor) for 10 seconds, or upload a
        recording. The first 3 recordings learn that machine&rsquo;s normal sound. After that, every recording
        says whether it sounds normal or off, and why: what changed in the sound, this machine&rsquo;s
        detector, and a classifier trained on real machine faults.
        {data?.site_public ? " The verdict shows here." : " Then send it to any WhatsApp number below."}
      </p>
      <label className="small">
        Machine
        <select className="input" value={mid ?? ""} onChange={(e) => setMachine(e.target.value)}>
          {(data?.machines ?? []).map((x) => (
            <option key={x.id} value={x.id}>
              {x.name} ({x.id})
              {x.phone
                ? ` · ${x.state === "learning" ? `learning ${x.checks.done}/${x.checks.target}` : "normal learned"}`
                : ""}
            </option>
          ))}
        </select>
      </label>
      <p className="tiny muted">
        Something else, like a car engine? Pick any slot: its first 3 recordings become that sound&rsquo;s
        normal. The classifier only learned fans, pumps, valves and slide rails, so for an engine go by
        &ldquo;what changed&rdquo;, not the fault guess.
      </p>
      {mid && (
        <div className="ph ph-embed">
          <CheckPanel key={mid} machine={mid} lang={lang} />
        </div>
      )}
      {mid && checks?.health?.status && (
        <p className="small">
          <b>Machine health</b>: {HEALTH[checks.health.status] ?? checks.health.status}
          {checks.checks.length && checks.checks[checks.checks.length - 1].risk !== null
            ? ` · ${(checks.checks[checks.checks.length - 1].risk as number).toFixed(2)}× its alarm level`
            : ""}
        </p>
      )}
      {mid && !data?.site_public && checks?.checks.length ? (
        <div className="wa-send">
          <b className="small">Send this result on WhatsApp</b>
          <input
            className="input"
            inputMode="tel"
            placeholder="+91 98xxx xxxxx"
            aria-label="WhatsApp number"
            value={to}
            onChange={(e) => setTo(e.target.value)}
          />
          <div className="row gap wa-send-row">
            <select
              className="input"
              aria-label="language"
              value={wlang}
              onChange={(e) => setWlang(e.target.value)}
            >
              {LANG_GROUPS.map(([group, langs]) => (
                <optgroup key={group} label={group}>
                  {langs.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.native}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            <button className="btn yes" disabled={sending || !to.trim()} onClick={() => void send()}>
              {sending ? "Sending…" : "Send on WhatsApp"}
            </button>
          </div>
          <label className="tiny muted wa-auto">
            <input type="checkbox" checked={auto} onChange={(e) => void setAutoSend(e.target.checked)} />
            Send every check to this number automatically
          </label>
          {saved && <p className="small muted">{saved}</p>}
        </div>
      ) : null}
      {!phone ? (
        <details open={!data?.alert.to}>
          <summary className="small">
            <b>Open on your phone</b>
          </summary>
          {qr}
        </details>
      ) : null}
      {m && checks?.checks.length ? (
        <div className="small demo-status">
          <div>
            <b>{m.name}</b>: last checks
          </div>
          {checks.checks
            .slice()
            .reverse()
            .map((c) => (
              <div key={c.id} className="mono tiny muted">
                {ago(c.ts)} ·{" "}
                {c.risk === null
                  ? "learning"
                  : `${c.risk.toFixed(2)}× alarm level${c.flagged ? " · sounds off" : ""}`}
              </div>
            ))}
        </div>
      ) : null}
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}
