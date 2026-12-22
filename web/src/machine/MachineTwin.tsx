// The machine-level digital twin: ?view=machine&m=A-G1. One machine close up, each part coloured by what
// the diagnosis says, with the live spectrum, the trend against its own alarm level, the forecast, the
// parts and their typical prices, the open case's trace, and the signed repair records. Readings come
// from the live state (one WebSocket, 2 Hz); the rest from /api/machine/{id}/twin. Every demo value is
// labelled on screen; the nameplate speed is an assumption and says so.
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { get, useLive, useMeta, type DiagnosisCard, type Machine } from "../api";
import { TwinNav } from "../iso/Nav";
import { P, statusColour } from "../iso/palette";
import { dayRange, useReducedMotion } from "../theme";
import { driverWord, engineWord } from "../cc/engine";
import { ApprovalCard } from "../ui/ApprovalBar";
import { Spectro2D } from "../ui/bits";
import { playClip, useHistory } from "../ui/hooks";
import type { TwinPart } from "./MachineModel";
import "./machine.css";

const MachineModel = lazy(() => import("./MachineModel").then((x) => ({ default: x.MachineModel })));

interface TraceStep {
  at: string;
  event: string;
  engine: string;
  reasoning: string;
  tools: { tool: string; ok: boolean; summary: string }[];
  reply: string | null;
  outcome: string | null;
  grounding_ok: boolean;
  model?: string | null;
}
interface Twin {
  machine: {
    id: string;
    factory: string;
    name: string;
    name_local: string;
    type: string;
    shape: Machine["shape"];
    motor_hp: number | null;
    factory_name: string | null;
    nominal_rpm: number | null;
    rpm_is_assumed: boolean;
  };
  label: "LIVE" | "DEMO";
  status: string;
  risk: number | null;
  days_rising: number;
  fault: string | null;
  parts: TwinPart[];
  card: DiagnosisCard | null;
  card_text: string | null;
  trace: {
    cases: {
      case: string;
      machine: string;
      state?: string | null;
      driver?: string | null;
      steps: TraceStep[];
    }[];
    error?: string;
  };
  records: {
    id: number;
    record: {
      verification: { outcome: string; before?: number; after?: number };
      repaired_at?: string;
      mechanic?: string;
      demo_note?: string;
    };
    sha256: string;
  }[];
  lang: string;
}

const WORDS: Record<string, string> = {
  ok: "Normal",
  watch: "Watch",
  alarm: "Alarm",
  early_match: "Early match",
  learning: "Learning its normal",
  no_data: "No reading yet",
};
const inr = (v: number) => "₹" + Math.round(v).toLocaleString("en-IN");

export function MachineTwinScreen({ id }: { id: string }) {
  const state = useLive();
  const meta = useMeta();
  const reduced = useReducedMotion();
  const [twin, setTwin] = useState<Twin | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [explode, setExplode] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const tick = state?.tick ?? -1;
  const m = state?.machines.find((x) => x.id === id) ?? null;
  const hist = useHistory(id, tick);
  useEffect(() => {
    let on = true;
    get<Twin>(`/api/machine/${id}/twin`)
      .then((t) => on && setTwin(t))
      .catch((e: Error) => on && setErr(e.message));
    return () => {
      on = false;
    };
  }, [id, tick, state?.version]);
  const rows = useMemo(() => (hist.data?.machine === id ? hist.data.rows : []), [hist.data, id]);

  if (err) return <main className="mt boot">Machine twin: {err}</main>;
  if (!state || !meta || !twin || !m) return <main className="mt boot">Dhadkan · Machine Twin</main>;
  const colour = statusColour(twin.status);
  const card = twin.card;
  const fc = m.forecast;
  const named = twin.parts.find((p) => p.health === "fault");
  const back = "/";

  return (
    <main className="mt">
      <header className="mt-head">
        <div className="mt-nav">
          <button
            className="mt-back"
            onClick={() => (history.length > 1 ? history.back() : location.assign(back))}
            aria-label="back to the factory"
          >
            ← back
          </button>
          <TwinNav here="machine" machine={{ id: m.id, name: m.name }} />
        </div>
        <div>
          <h1>
            {twin.machine.name} <span lang="hi">{twin.machine.name_local}</span>
            <b className={`mt-label ${twin.label.toLowerCase()}`}>{twin.label}</b>
          </h1>
          <p className="mt-sub mono">
            {twin.machine.factory_name} · {twin.machine.type} · {twin.machine.id}
            {twin.machine.motor_hp ? ` · ${twin.machine.motor_hp} HP` : ""}
            {twin.machine.nominal_rpm ? ` · ${twin.machine.nominal_rpm} rpm (assumed nameplate)` : ""}
          </p>
        </div>
        <div className="mt-status" style={{ borderColor: colour }}>
          <i style={{ background: colour }} />
          <span>{WORDS[twin.status] ?? twin.status}</span>
          <small className="mono">
            {twin.risk != null
              ? `${twin.risk >= 10 ? twin.risk.toFixed(0) : twin.risk.toFixed(2)}× alarm`
              : "–"}
            {twin.days_rising > 0 ? ` · rising ${twin.days_rising} d` : ""}
          </small>
        </div>
      </header>

      <section className="mt-stage" aria-label="3D model">
        <Suspense fallback={<div className="mt-skel">loading the model…</div>}>
          <MachineModel
            m={m}
            parts={twin.parts}
            rpm={twin.machine.nominal_rpm}
            explode={explode}
            hovered={hover}
            onHover={setHover}
            reduced={reduced}
          />
        </Suspense>
        <div className="mt-stage-ui">
          <label className="mono">
            pull apart
            <input
              type="range"
              min={0}
              max={1}
              step={0.01}
              value={explode}
              onChange={(e) => setExplode(Number(e.target.value))}
              aria-label="pull the machine apart"
            />
          </label>
          <p className="mt-legend mono">
            <i style={{ background: P.alert }} /> named by the diagnosis
            <i style={{ background: P.amber }} /> wear part, machine at watch
            <i style={{ background: P.teal }} /> nothing points here
          </p>
          <p className="mt-note">
            Shakes with the live 1 s score; turns at the assumed nameplate speed. Colours come from the one
            named fault, not from a sensor on each part.
          </p>
        </div>
      </section>

      <aside className="mt-col mt-left">
        <Panel title="Parts" note={named ? `${named.name.en}: named by the diagnosis` : "no fault named"}>
          <ul className="mt-parts">
            {twin.parts.map((p) => (
              <li
                key={p.id}
                className={`${p.health} ${hover === p.id ? "hot" : ""}`}
                onMouseEnter={() => setHover(p.id)}
                onMouseLeave={() => setHover(null)}
              >
                <i />
                <span>
                  {p.name.en} <small lang="hi">{p.name.hi}</small>
                </span>
                <small className="mono">{p.wears ? "wear part" : ""}</small>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel title="Live sound" note="64 mel bands, 2 Hz">
          <Spectro2D m={m} height={88} />
          <div className="mt-row">
            {(["before", "now"] as const).map((w) => (
              <button
                key={w}
                className="mt-btn"
                onClick={() => playClip(`/api/explain/${m.id}/${w}.wav`, setErr)}
              >
                {w === "before" ? "Before · 3 s" : "Now · 3 s"}
              </button>
            ))}
          </div>
        </Panel>
        <Panel
          title="Trend"
          note={`last ${hist.data?.days ?? 14} days · dashed = this machine's alarm level`}
        >
          <Trend rows={rows} colour={colour} />
          <p className="mt-fc mono">
            {!fc || fc.status === "too_few"
              ? "forecast: too few readings"
              : fc.status === "estimate"
                ? `maintenance threshold: ${dayRange(fc.low, fc.high, " days")} (range; mid ${fc.mid})`
                : fc.status === "at_fault_level"
                  ? "already at the maintenance threshold"
                  : fc.status === "no_trend"
                    ? "no clear trend"
                    : fc.status === "not_separable"
                      ? "maintenance threshold not yet separable from normal"
                      : fc.status}
          </p>
        </Panel>
      </aside>

      <aside className="mt-col mt-right">
        <Panel
          title="Diagnosis"
          note={
            card
              ? card.named_by
                ? `named by ${card.named_by}`
                : "from the fault table"
              : "nothing to say yet"
          }
        >
          {card ? (
            <div className="mt-diag">
              <p className="mt-fault">
                {card.name?.en ?? "unknown"} <span lang="hi">{card.name?.hi}</span>
              </p>
              {card.what && <p>{card.what.en}</p>}
              {card.fix && (
                <dl>
                  <dt>part</dt>
                  <dd>{card.fix.part.en}</dd>
                  <dt>price</dt>
                  <dd>
                    {card.fix.price_inr
                      ? `${inr(card.fix.price_inr[0])}–${inr(card.fix.price_inr[1])} ${card.fix.price_unit}`
                      : "–"}
                  </dd>
                  <dt>labour</dt>
                  <dd>
                    {card.fix.labour_hours[0]}–{card.fix.labour_hours[1]} h · {card.fix.technician.en}
                  </dd>
                </dl>
              )}
              {card.money && (
                <div className="mt-money">
                  <div>
                    <small>fix now</small>
                    <b>
                      {inr(card.money.repair_inr[0])}–{inr(card.money.repair_inr[1])}
                    </b>
                    <small>+ {inr(card.money.planned_stop_inr)} stopped work</small>
                  </div>
                  <div>
                    <small>wait {card.money.wait_days} d</small>
                    <b>
                      {Math.round(card.money.p_fault_within_wait * 100)}% of {inr(card.money.breakdown_inr)}
                    </b>
                  </div>
                </div>
              )}
              <p className="mt-disc">{card.disclaimer.en}</p>
            </div>
          ) : (
            <p className="mt-dim">
              The machine is {WORDS[twin.status] ?? twin.status}. A diagnosis appears at watch or alarm.
            </p>
          )}
        </Panel>
        <ApprovalCard machine={m} messages={state.messages} factories={meta.factories} route={state.route} />
        <Panel
          title="The agent's case"
          note={twin.trace.cases.length ? `${twin.trace.cases.length} case(s), newest first` : "no case yet"}
        >
          {twin.trace.cases.length === 0 && (
            <p className="mt-dim">The planner opens a case at the first alarm.</p>
          )}
          {twin.trace.cases.map((c) => (
            <div key={c.case}>
              <p className="mono mt-dim">
                {c.case === "-" ? "no case open yet" : `case ${c.case}`} · {c.state ?? "—"} ·{" "}
                {driverWord(c.driver)}
              </p>
              <ol className="mt-trace">
                {c.steps.map((s, k) => (
                  <li key={k} className={s.grounding_ok ? "" : "bad"}>
                    <b>{s.event}</b> <small className="mono">{engineWord(s.engine, s.model ?? null)}</small>
                    {s.tools.length > 0 && (
                      <span className="mono">
                        {s.tools.map((t) => (t.ok ? "" : "✗ ") + t.tool).join(" → ")}
                      </span>
                    )}
                    {s.outcome && <em>{s.outcome}</em>}
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </Panel>
        <Panel title="Repair records" note={twin.records.length ? "signed (Ed25519)" : "none yet"}>
          {twin.records.length === 0 && (
            <p className="mt-dim">A verified repair writes a signed record here.</p>
          )}
          <ul className="mt-recs">
            {twin.records.map((r) => (
              <li key={r.id}>
                <a href={`/api/records/${r.id}.pdf`} target="_blank" rel="noreferrer">
                  #{r.id} · {r.record.verification.outcome}
                </a>
                <small className="mono">
                  {r.record.repaired_at ?? ""}
                  {r.record.verification.before != null
                    ? ` · ${r.record.verification.before.toFixed(2)} → ${r.record.verification.after?.toFixed(2)}`
                    : ""}
                </small>
                {r.record.demo_note && <small className="mt-dim">{r.record.demo_note}</small>}
              </li>
            ))}
          </ul>
        </Panel>
      </aside>
      <p className="mt-tag">
        {twin.label === "DEMO"
          ? "Demo data: a demo factory replaying real recordings (DCASE, NASA IMS)."
          : "Live: fed by the phone or laptop recorder."}
      </p>
    </main>
  );
}

function Panel({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="mt-panel">
      <header>
        <h2>{title}</h2>
        {note && <small className="mono">{note}</small>}
      </header>
      {children}
    </section>
  );
}

function Trend({ rows, colour }: { rows: { risk: number }[]; colour: string }) {
  const W = 320,
    H = 80;
  const top = Math.max(1.5, ...rows.map((r) => r.risk));
  const y = (v: number) => H - (Math.min(v, top) / top) * (H - 6);
  const pts = rows.map((r, i) => `${(i / Math.max(1, rows.length - 1)) * W},${y(r.risk)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="mt-trend" aria-label="risk against the alarm level">
      <line x1={0} x2={W} y1={y(1)} y2={y(1)} stroke={P.alert} strokeDasharray="3 4" opacity={0.6} />
      {rows.length > 1 && <polyline points={pts} fill="none" stroke={colour} strokeWidth={2} />}
      {rows.length > 0 && <circle cx={W} cy={y(rows[rows.length - 1].risk)} r={3} fill={colour} />}
    </svg>
  );
}
