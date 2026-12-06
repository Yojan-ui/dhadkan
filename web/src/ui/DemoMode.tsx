// Demo mode: replay the real NASA IMS bearing failure on Loom 1 and send the alert to a judge's WhatsApp.
import { useState } from "react";
import { post, type State } from "../api";
import { alertWord } from "./Diagnosis";

// server/curveballs.py: [kind, button, what the agent should do]
const CURVEBALLS: [string, string, string][] = [
  ["machine_stopped", "Machine stopped", "readings from a stopped machine: the alarm is held, no WhatsApp"],
  [
    "sensor_muted",
    "Sensor muted",
    "no readings arrive: sensor lost, not machine stopped; the owner is asked to check",
  ],
  [
    "mechanic_no",
    "Mechanic says no",
    "the booked mechanic replies 2: the agent finds another (after the owner's 1)",
  ],
  [
    "owner_wait",
    "Owner says wait",
    "the owner replies 2: a re-check is scheduled; it asks again then, or sooner if worse",
  ],
  ["resume", "Resume readings", "readings from a running machine again"],
];

export function DemoMode({ state }: { state: State }) {
  const [to, setTo] = useState("");
  const [lang, setLang] = useState("hi");
  const [err, setErr] = useState<string | null>(null);
  const d = state.demo;
  const link = state.whatsapp.link;
  const alert = state.alerts.find((a) => a.machine === (d.machine ?? "A-G1") && a.kind === "alert");
  const [ball, setBall] = useState<string | null>(null);
  const curveball = async (kind: string) => {
    setErr(null);
    try {
      await post(`/api/demo/curveball/${kind}`, {});
      setBall(
        `${CURVEBALLS.find((c) => c[0] === kind)?.[1] ?? kind}: sent. The planner trace says how the agent re-planned.`,
      );
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const start = async (on: boolean) => {
    setErr(null);
    try {
      await post("/api/demo", { on, to: to.trim() || null, lang });
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="demo">
      <p className="small">
        Replays a real bearing failure: <b>NASA IMS test 2, bearing 1</b> (outer race, February 2004), run to
        destruction over 7 days, played as Loom 1&rsquo;s motor bearing. When its health score crosses the
        alarm, the fault-type classifier (trained on CWRU) names the fault from the vibration and the alert
        goes out on WhatsApp.
      </p>
      <label className="small">
        Judge&rsquo;s WhatsApp number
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
          <option value="hi">Hindi</option>
          <option value="hi_latn">Hindi (Roman script)</option>
          <option value="gu">Gujarati</option>
          <option value="mr">Marathi</option>
          <option value="ta">Tamil (தமிழ்)</option>
          <option value="te">Telugu (తెలుగు)</option>
          <option value="kn">Kannada (ಕನ್ನಡ)</option>
          <option value="ml">Malayalam (മലയാളം)</option>
          <option value="bn">Bengali (বাংলা)</option>
          <option value="pa">Punjabi (ਪੰਜਾਬੀ)</option>
          <option value="or">Odia (ଓଡ଼ିଆ)</option>
          <option value="en">English</option>
        </select>
      </label>
      <div className="row gap">
        <button className="btn yes" onClick={() => start(true)} disabled={d.on}>
          {d.on ? "Running…" : "Start Demo mode"}
        </button>
        <button className="btn ghost" onClick={() => start(false)} disabled={!d.on}>
          Stop
        </button>
      </div>
      <p className="small muted">
        WhatsApp provider: <span className="mono">{state.whatsapp.provider}</span>
        {state.whatsapp.provider === "dry_run" &&
          " (no keys in .env: the message is built and logged, not sent; a Meta test number only reaches numbers registered on it)"}
        {link && link.linked && " · linked, ready to send"}
      </p>
      {link && !link.linked && <p className="small accent">WhatsApp won&rsquo;t send: {link.hint}.</p>}
      {d.phase !== "off" && (
        <div className="small mono demo-status">
          <div>
            {d.phase}
            {d.readings ? ` · reading ${d.at ?? 0} of ${d.readings}` : ""}
          </div>
          {d.classified && (
            <div>
              classifier: {d.classified.class.replace("_", " ")} (
              {Object.entries(d.classified.p)
                .map(([k, v]) => `${k.replace("_", " ")} ${Math.round(v * 100)}%`)
                .join(", ")}
              ) · IMS truth: outer race
            </div>
          )}
          {alert && <div>WhatsApp {alertWord(alert)}</div>}
        </div>
      )}
      {d.machine && (
        <div className="demo-curveballs">
          <p className="small">
            <b>Curveballs</b> <span className="mono tiny">SIMULATED</span>: surprises the agent must re-plan
            around. Nothing here controls a machine; &ldquo;machine stopped&rdquo; only plays readings from a
            stopped one.
          </p>
          <div className="row gap wrap">
            {CURVEBALLS.map(([kind, label, hint]) => (
              <button key={kind} className="btn ghost small" title={hint} onClick={() => curveball(kind)}>
                {label}
              </button>
            ))}
          </div>
          {ball && <p className="small muted">{ball}</p>}
        </div>
      )}
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}
