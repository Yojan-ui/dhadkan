// Demo mode: replay the real NASA IMS bearing failure on one loom and send the alert to a judge's WhatsApp.
import { useEffect, useState } from "react";
import { get, post, type State } from "../api";
import { LANG_GROUPS, LANG_LIST } from "../langs";
import { saved } from "../saved";
import { fmtT } from "../theme";
import { Tabs } from "./bits";

const LANG_KEY = "dhadkan.demoLang"; // the judge's language survives a reload, so Start never sends a stale pick
const langName = (code?: string) => {
  const l = LANG_LIST.find((x) => x.code === code);
  return l ? (l.label === l.native ? l.label : `${l.label} (${l.native})`) : (code ?? "");
};
import { alertWord } from "./Diagnosis";
import { VoiceTry } from "./VoiceTry";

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

interface Phones {
  mechanic: string | null;
  mechanic_mode?: "real" | "demo" | "none";
  mechanic_thread: { dir: "in" | "out"; text: string | null }[];
}

// The mechanic's replies when the mechanic is a demo phone (+0 ..., DHADKAN_DEMO_MECHANIC=1 or a dry run): what
// the repair loop needs after the owner's 1. They go through /api/wa/simulate, the webhook's own path; nothing
// is sent anywhere. With a real mechanic number this row stays hidden: the mechanic answers on their phone.
const MECH_REPLIES: [string, string][] = [
  ["1", "1 · coming"],
  ["raste mein 20 min", "On the way"],
  ["photo", "Photo…"], // a picture of the old part: Done is refused without one
  ["ho gaya: bearing badla", "Done"],
];

function toB64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

function DemoMechanic({ factory, tick }: { factory: string; tick: number }) {
  const [p, setP] = useState<Phones | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    get<Phones>(`/api/wa/phones?factory=${encodeURIComponent(factory)}`)
      .then((r) => on && setP(r))
      .catch(() => undefined);
    return () => {
      on = false;
    };
  }, [factory, tick]);
  if (!p || p.mechanic_mode !== "demo") return null;
  const job = [...p.mechanic_thread].reverse().find((m) => m.dir === "out" && m.text)?.text;
  const say = async (body: Record<string, unknown>) => {
    setErr(null);
    try {
      await post("/api/wa/simulate", { role: "mechanic", factory, ...body });
      setP(await get<Phones>(`/api/wa/phones?factory=${encodeURIComponent(factory)}`));
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="demo-curveballs">
      <p className="small">
        <b>Mechanic</b> <span className="mono tiny">DEMO PHONE</span>: answer the job as the mechanic. Nothing
        is sent to anyone.
      </p>
      <p className="small muted">
        {job ? `Last to the mechanic: ${job.slice(0, 140)}` : "No job yet: it comes after the owner's 1."}
      </p>
      <div className="row gap wrap">
        {MECH_REPLIES.map(([text, label]) =>
          text === "photo" ? (
            <label
              key={text}
              className={`btn ghost small${job ? "" : " disabled"}`}
              title="the repair needs a photo of the old part before Done"
            >
              {label}
              <input
                type="file"
                accept="image/*"
                hidden
                disabled={!job}
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (f) await say({ image_b64: await toB64(f), mime: f.type });
                }}
              />
            </label>
          ) : (
            <button key={text} className="btn ghost small" disabled={!job} onClick={() => void say({ text })}>
              {label}
            </button>
          ),
        )}
      </div>
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}

function BearingDemo({ state }: { state: State }) {
  const [to, setTo] = useState("");
  const [lang, setLangState] = useState(() => saved(LANG_KEY) || "hi");
  const setLang = (v: string) => {
    saved(LANG_KEY, v);
    setLangState(v);
  };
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
        destruction over 7 days, played as {state.demo.name ?? "Loom 1"}&rsquo;s motor bearing. When its
        health score crosses the alarm, the fault-type classifier (trained on CWRU) names the fault from the
        vibration and the alert goes out on WhatsApp.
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
        <button className="btn yes" onClick={() => start(true)} disabled={d.on}>
          {d.on ? "Running…" : `Start Demo mode in ${langName(lang).split(" (")[0]}`}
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
          {d.lang && <div>every WhatsApp message in: {langName(d.lang)}</div>}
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
            <b>Curveballs</b> <span className="mono tiny">DEMO</span>: surprises the agent must re-plan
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
      {d.machine && (
        <DemoMechanic
          factory={state.machines.find((m) => m.id === d.machine)?.factory ?? "A"}
          tick={state.tick}
        />
      )}
      <VoiceTry
        lang={lang}
        factory={state.machines.find((m) => m.id === (d.machine ?? "A-G1"))?.factory ?? "A"}
        dryRun={state.whatsapp.provider === "dry_run"}
      />
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}

/** The scripted 14-day replay: the whole estate from empty, with a fault growing live. */
function StoryDemo({ state, faultMachine }: { state: State; faultMachine: string }) {
  const [err, setErr] = useState<string | null>(null);
  const r = state.replay;
  const [asked, setAsked] = useState(false); // pressed, and the server's next state has not said so yet
  useEffect(() => setAsked(false), [r.on]);
  const start = async (on: boolean) => {
    setErr(null);
    setAsked(on);
    try {
      await post("/api/replay", { on });
    } catch (e) {
      setAsked(false);
      setErr((e as Error).message);
    }
  };
  return (
    <div className="demo">
      <p className="small">
        Restarts the three factories from empty: records 14 days of readings, then plays live. A fault starts
        on <span className="mono">{faultMachine}</span> at 0:40.
      </p>
      <div className="row gap">
        <button className="btn yes" onClick={() => start(true)} disabled={r.on || asked}>
          {r.on ? "Running…" : asked ? "Starting…" : "Start the 14-day story"}
        </button>
        <button className="btn ghost" onClick={() => start(false)} disabled={!r.on && !asked}>
          Stop
        </button>
      </div>
      {r.on && (
        <div className="small mono demo-status">
          {r.t === null
            ? `recording 14 days: ${Math.round((r.progress ?? 0) * 100)}%`
            : `${fmtT(r.t)} · ${r.phase}`}
        </div>
      )}
      <p className="small muted">
        The factories are a demo; the machine sounds are real public recordings. Starting clears the readings
        on screen. Keyboard: D.
      </p>
      {err && <p className="small accent">{err}</p>}
    </div>
  );
}

/** Both demos behind one button. Both stay mounted, so a typed number survives a look at the other tab. */
export function DemoMode({ state, faultMachine }: { state: State; faultMachine: string }) {
  const [tab, setTab] = useState<"bearing" | "story">(state.replay.on ? "story" : "bearing");
  return (
    <>
      <Tabs
        label="which demo"
        value={tab}
        onChange={setTab}
        tabs={[
          ["bearing", "Alert on WhatsApp"],
          ["story", "14-day story"],
        ]}
      />
      <div hidden={tab !== "bearing"}>
        <BearingDemo state={state} />
      </div>
      <div hidden={tab !== "story"}>
        <StoryDemo state={state} faultMachine={faultMachine} />
      </div>
    </>
  );
}
