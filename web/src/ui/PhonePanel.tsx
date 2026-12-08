// "Record with phone": the way in to the owner's phone check (/record, server/phone.py). A QR code for the phone
// (it needs the https tunnel: phones only give a page the microphone over https), who hears the verdict on
// WhatsApp and in which language, and the latest checks of the chosen machine as they arrive.
import { useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { LANG_GROUPS } from "../langs";

interface LinkOut {
  public: string | null;
  https: boolean;
  local: string;
  machine: string | null;
  url: string | null;
  qr_svg: string | null;
  how: string | null;
  alert: { to: string | null; lang: string | null; set_here: boolean };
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
}

const ago = (ts: number) => {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
};

export function PhonePanel() {
  const [machine, setMachine] = useState<string | null>(null);
  const [data, setData] = useState<LinkOut | null>(null);
  const [checks, setChecks] = useState<ChecksOut | null>(null);
  const [to, setTo] = useState("");
  const [lang, setLang] = useState("hi");
  const [saved, setSaved] = useState<string | null>(null);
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
    setTo(data.alert.to ?? "");
    if (data.alert.lang) setLang(data.alert.lang);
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

  const save = async () => {
    setErr(null);
    try {
      await post("/api/phone/alert-to", { to: to.trim() || null, lang });
      setSaved(
        to.trim()
          ? `Verdicts go to ${to.trim()} (${lang})`
          : "No number: only a check that sounds off is sent, to the owner on file",
      );
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const m = data?.machines.find((x) => x.id === mid);
  return (
    <div className="demo phone-panel">
      <p className="small">
        Check a machine with a phone: place the phone on the machine (or hold it still close to it) for 10
        seconds, or upload a recording. The first 3 recordings learn that machine&rsquo;s normal sound; every
        recording after that gets a verdict (&ldquo;sounds normal&rdquo; or &ldquo;sounds off: likely
        &hellip;&rdquo;) on the phone and on WhatsApp.
      </p>
      <label className="small">
        Machine
        <select className="input" value={mid ?? ""} onChange={(e) => setMachine(e.target.value)}>
          {(data?.machines ?? []).map((x) => (
            <option key={x.id} value={x.id}>
              {x.name} ({x.id})
              {x.phone
                ? ` · phone ${x.state === "learning" ? `learning ${x.checks.done}/${x.checks.target}` : "ready"}`
                : ""}
            </option>
          ))}
        </select>
      </label>
      {data?.url && data.qr_svg ? (
        <div className="phone-qr">
          <div className="qr" dangerouslySetInnerHTML={{ __html: data.qr_svg }} />
          <div className="small">
            <b>Scan with the phone&rsquo;s camera</b>
            <ol>
              <li>Open the link (ngrok may ask once: tap &ldquo;Visit Site&rdquo;).</li>
              <li>Allow the microphone.</li>
              <li>Tap &ldquo;Check (10 seconds)&rdquo;, or &ldquo;Or upload a recording&rdquo;.</li>
            </ol>
            <a className="mono tiny break" href={data.url} target="_blank" rel="noreferrer">
              {data.url.split("#")[0]}
            </a>
          </div>
        </div>
      ) : (
        <p className="small accent">
          No https link yet, so a phone can&rsquo;t use its microphone here. Start the tunnel on this
          computer: <span className="mono">make tunnel</span> (Windows:{" "}
          <span className="mono">.\dev.ps1 tunnel</span>). This panel picks it up by itself.
        </p>
      )}
      <label className="small">
        WhatsApp number for the verdict
        <input
          className="input"
          inputMode="tel"
          placeholder="+91 98xxx xxxxx"
          value={to}
          onChange={(e) => setTo(e.target.value)}
        />
      </label>
      <label className="small">
        Language{" "}
        <select className="input" value={lang} onChange={(e) => setLang(e.target.value)}>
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
      </label>
      <div className="row gap">
        <button className="btn yes" onClick={() => void save()}>
          Save
        </button>
        {saved && <span className="small muted">{saved}</span>}
      </div>
      {m && (
        <div className="small demo-status">
          <div>
            <b>{m.name}</b>:{" "}
            {!m.phone
              ? "no phone recordings yet"
              : m.state === "learning"
                ? `learning its normal sound, ${m.checks.done} of ${m.checks.target} recordings`
                : "normal learned, each recording gets a verdict"}
          </div>
          {checks?.verdict && (
            <div className={checks.verdict.kind === "off" ? "accent" : ""}>{checks.verdict.text}</div>
          )}
          {checks?.checks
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
      )}
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}
