// One machine, in the right column. On top, always: what is wrong in one sentence, three numbers, and the
// owner's question. Under it, one tab at a time: Now (sound, what changed), Repair (diagnosis, cost, papers),
// History (time machine, countdown), Details (the numbers behind it, simulate controls, links).
import { useEffect, useState } from "react";
import type { Alert, Explanation, Factory, History, Machine, Message, Meta, Route } from "../api";
import { get, post, store, useFrame } from "../api";
import {
  fmtClock,
  inr,
  mechanicLine,
  SHAPE_WORD,
  isBearingRun,
  sourceWord,
  STATUS_WORD,
  timesAlarm,
  twinState,
  type Twin,
} from "../theme";
import { ApprovalCard } from "./ApprovalBar";
import { AskLine } from "./Ask";
import { daysShort, shortReason } from "./Attention";
import { DiagnosisBlock } from "./Diagnosis";
import { HealthRing, OwnerOnly, ScoreTrace, Spectro2D, Tabs } from "./bits";
import { ExplainCard } from "./Explain";
import { ForecastBlock } from "./Forecast";
import { PapersBlock } from "./Papers";
import { RepairPlan } from "./RepairPlan";
import type { Loaded } from "./hooks";
import { playClip, stopClip } from "./hooks";
import { TimeMachine } from "./TimeMachine";

export interface TM {
  idx: number | null;
  playing: boolean;
  setIdx: (i: number) => void;
  play: () => void;
  live: () => void;
}

const TABS = [
  ["now", "Now"],
  ["repair", "Repair"],
  ["history", "History"],
  ["details", "Details"],
] as const;
type Tab = (typeof TABS)[number][0];

const STATE_WORD: Record<Twin, string> = {
  normal: "Normal",
  watch: "Watch",
  alert: "Alert",
  offline: "No signal",
  learning: "Learning",
};

export function MachinePanel({
  m,
  meta,
  tickHours,
  onClose,
  flat,
  hist,
  ex,
  tm,
  messages,
  route,
  hotBands = null,
  alerts,
  tick,
  version,
  onAsk,
  onInside,
}: {
  m: Machine;
  meta: Meta;
  tickHours: number;
  onClose: () => void;
  flat?: boolean;
  hist: Loaded<History>;
  ex: Loaded<Explanation>;
  tm: TM;
  messages: Message[];
  route: Route | null;
  hotBands?: [number, number] | null;
  alerts: Alert[];
  tick: number;
  version: number;
  /** a question typed here opens the chat with this machine in mind */
  onAsk: (text: string) => void;
  /** phones: open this machine up in the 3D view, from the list too */
  onInside?: () => void;
}) {
  const f = meta.factories.find((x) => x.id === m.factory) as Factory;
  const frame = useFrame()[m.id];
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("now"); // kept from machine to machine, so the same thing can be compared
  useEffect(() => {
    store.prefill(m.id);
    return stopClip;
  }, [m.id]);
  const ev = meta.eval?.types[m.type];
  const head = ev?.conditions[ev.headline];
  const unit = ev?.per_unit[m.source];
  const l = m.latest;
  const past = tm.idx !== null;
  const flagged = m.status === "alarm" || m.status === "early_match" || m.status === "watch";
  const sound = (kind: "live" | "normal") => {
    setErr(null);
    const q = kind === "live" && past && l ? `?tick=${l.tick}` : "";
    playClip(`/api/audio/${m.id}/${kind}.wav${q}`, setErr);
  };

  const tw = twinState(m);
  const days = daysShort(m);
  return (
    <aside className="panel" aria-label={`${m.name} details`}>
      <header className="p-head">
        <HealthRing m={m} size={36} />
        <div className="p-name">
          <div className="title">{m.name}</div>
          <div className="small muted">{f.name}</div>
        </div>
        <span className={`state state-${tw}`}>
          {m.operating?.running === false ? "Stopped" : !m.latest ? "No reading" : STATE_WORD[tw]}
        </span>
        <button className="btn ghost p-close" onClick={onClose} aria-label="close" title="Esc">
          ✕
        </button>
      </header>

      {past && l && (
        <div className="p-past small">
          <span>
            Showing <b className="mono">{fmtClock(l.ts)}</b>
          </span>
          <button className="btn ghost" onClick={tm.live}>
            Back to live
          </button>
        </div>
      )}

      <p className={`say ${m.status === "alarm" || m.status === "early_match" ? "hot" : ""}`}>
        {tw === "offline" && m.latest && !past
          ? `${shortReason(m)}. Its last reading: ${mechanicLine(m, meta.factories)}`
          : mechanicLine(m, meta.factories)}
      </p>

      <dl className="facts">
        <div>
          <dt>of its alarm level</dt>
          <dd className="mono">{m.status === "learning" || m.risk3 == null ? "--" : timesAlarm(m.risk3)}</dd>
        </div>
        <div>
          <dt>time left</dt>
          <dd className="mono">{days || "--"}</dd>
        </div>
        <div>
          <dt>at risk in 2 days</dt>
          <dd className={`mono ${m.rupees_at_risk > 0 ? "accent" : ""}`}>
            {past ? "--" : inr(m.rupees_at_risk)}
          </dd>
        </div>
      </dl>

      {!past && <ApprovalCard machine={m} messages={messages} factories={meta.factories} route={route} />}

      {!past && <AskLine label={`Ask about ${m.name}`} onAsk={onAsk} />}

      {onInside && !past && (
        <button className="btn ghost p-inside" onClick={onInside}>
          Look inside {m.name}
        </button>
      )}

      <Tabs label={`${m.name}: what to show`} tabs={TABS} value={tab} onChange={setTab} />

      {tab === "now" && (
        <>
          {!past && <OperatingLine m={m} />}
          <section className="spec-block">
            <div className="row between small">
              <b>{past ? "That reading's sound" : "Live sound"}</b>
              <span className="muted mono">
                {frame ? `${frame.energy.toFixed(0)} dBFS · ${timesAlarm(frame.risk)} alarm` : ""}
              </span>
            </div>
            <Spectro2D m={m} height={flat ? 110 : 84} hotBands={hotBands} />
            <ScoreTrace m={m} />
            <div className="tiny muted">High pitch on top. Line = its score, dashed = its alarm level.</div>
            <div className="btn-row">
              <button className="btn" onClick={() => sound("live")}>
                {past ? "Play that reading" : "Play live"}
              </button>
              <button className="btn ghost" onClick={() => sound("normal")}>
                Play its normal
              </button>
              <button className="btn ghost" onClick={stopClip} aria-label="stop">
                Stop
              </button>
            </div>
            {err && <p className="small accent">{err}</p>}
          </section>
          {flagged && !past && <ExplainCard id={m.id} ex={ex} />}
        </>
      )}

      {tab === "repair" && (
        <>
          <LearnedTag id={m.id} tick={tick} />
          <RepairPlan machine={m.id} version={version}>
            <RepairLine m={m} />
          </RepairPlan>
          {past ? (
            <p className="small muted">
              The diagnosis is for the machine as it is now. Go back to live to see it.
            </p>
          ) : flagged ? (
            <DiagnosisBlock id={m.id} tick={tick} alerts={alerts} />
          ) : (
            <p className="small muted">Nothing to repair: this machine is not near its alarm level.</p>
          )}
          <PapersBlock id={m.id} tick={tick} />
        </>
      )}

      {tab === "history" && (
        <>
          {hist.data ? (
            <TimeMachine
              hist={hist.data}
              idx={tm.idx}
              playing={tm.playing}
              onIdx={tm.setIdx}
              onPlay={tm.play}
              onLive={tm.live}
            />
          ) : hist.error ? (
            <p className="small muted">Couldn&rsquo;t load this machine&rsquo;s history: {hist.error}.</p>
          ) : (
            <div className="skel" style={{ height: 112 }} aria-label="loading history" />
          )}
          <ForecastBlock m={m} rows={hist.data?.rows ?? []} tickHours={tickHours} />
        </>
      )}

      {tab === "details" && (
        <>
          <table className="kv mono">
            <tbody>
              <tr>
                <th>machine</th>
                <td>
                  {m.id} · {SHAPE_WORD[m.shape]}
                </td>
              </tr>
              <tr>
                <th>status</th>
                <td>{STATUS_WORD[m.status]}</td>
              </tr>
              <tr>
                <th>last 3 readings</th>
                <td>{m.risk3 == null ? "--" : `${timesAlarm(m.risk3)} alarm`}</td>
              </tr>
              <tr>
                <th>this reading</th>
                <td>
                  {l
                    ? `${timesAlarm(l.risk)} alarm (score ${l.score.toFixed(3)} / ${l.threshold.toFixed(3)})`
                    : "--"}
                </td>
              </tr>
              <tr>
                <th>registry</th>
                <td>
                  {l?.match_cos != null && l.match_level != null
                    ? `cos ${l.match_cos.toFixed(2)} vs flag ${l.match_level.toFixed(2)}`
                    : "no fingerprint of this type"}
                </td>
              </tr>
              {m.known_fault && (
                <tr>
                  <th>fault</th>
                  <td>
                    {m.known_fault}
                    {m.registry?.owner_label ? ` ("${m.registry.owner_label}")` : ""}
                  </td>
                </tr>
              )}
              <tr>
                <th>mode</th>
                <td>
                  {m.mode}
                  {m.mode === "onset" ? ` ${m.mix.toFixed(2)} SYNTHETIC` : ""}
                </td>
              </tr>
              <tr>
                <th>clip</th>
                <td className="clip">{l?.clip ?? "--"}</td>
              </tr>
            </tbody>
          </table>
          <p className="small muted">
            Recording: {sourceWord(m)}.{" "}
            {/* the bearing run is scored by its own model (edge/ims.py), so the sound model's figure is not its */}
            {head && !isBearingRun(m) && (
              <>
                The {m.type} model scored AUC <span className="mono">{head.auc.toFixed(3)}</span>, pAUC{" "}
                <span className="mono">{head.pauc.toFixed(3)}</span> on held-out clips
                {unit ? (
                  <>
                    {" "}
                    (this unit <span className="mono">{unit.auc.toFixed(3)}</span>)
                  </>
                ) : null}
                , run <span className="mono">{meta.eval?.run_id}</span>.
              </>
            )}
          </p>
          {!past && <SimulateBlock m={m} />}
          <div className="links small">
            <a href={`/?view=machine&m=${m.id}`}>Open the close-up view of {m.name}</a>
            <a href={`/api/report/${f.id}.pdf`} target="_blank" rel="noreferrer">
              Savings report for {f.name} (PDF)
            </a>
          </div>
        </>
      )}
    </aside>
  );
}

/** Running and sensor state, as the backend reports it, on one line. */
function OperatingLine({ m }: { m: Machine }) {
  const op = m.operating;
  if (!op) return null;
  const run = op.running === false ? "Stopped" : op.running === null ? "Running state unknown" : "Running";
  const sensor =
    op.sensor === "live"
      ? "sensor live"
      : op.sensor === "stale"
        ? `no new reading since ${fmtClock(op.last_ts)}`
        : op.sensor === "lost"
          ? `sensor signal lost, last reading ${fmtClock(op.last_ts)}`
          : "no reading yet";
  return (
    <p className="small muted op-line">
      {run} · {sensor}
      {op.simulated && " · DEMO state"}
    </p>
  );
}

/** The booked job and the last repair, when there is one. */
function RepairLine({ m }: { m: Machine }) {
  const mt = m.maintenance;
  if (!mt || !(mt.job_booked || mt.last_repair)) return null;
  return (
    <p className="small op-line">
      {mt.job_booked && `Mechanic job ${mt.job_status ?? "sent"}. `}
      {mt.last_repair &&
        `Last repair ${fmtClock(mt.last_repair.at)}: ${mt.last_repair.outcome ?? "not verified yet"}.`}
    </p>
  );
}

/** Pretend the machine stopped or the sensor dropped out. Only the simulated state changes, never a machine. */
function SimulateBlock({ m }: { m: Machine }) {
  const op = m.operating;
  const [busy, setBusy] = useState(false);
  if (!op) return null;
  const set = (body: { run?: string; sensor?: string }) => {
    setBusy(true);
    post(`/api/machine/${m.id}/operating`, body)
      .catch(() => undefined)
      .finally(() => setBusy(false));
  };
  return (
    <section className="op-block small">
      <b>Demo controls</b>
      <span className="muted">Changes the demo state on screen only. Nothing here controls a machine.</span>
      <OwnerOnly>
        <div className="btn-row">
          <button
            className="btn ghost"
            disabled={busy}
            onClick={() => set({ run: op.run === "stopped" ? "running" : "stopped" })}
          >
            {op.run === "stopped" ? "Show it running" : "Show it stopped"}
          </button>
          <button
            className="btn ghost"
            disabled={busy}
            onClick={() => set({ sensor: op.sensor === "lost" ? "ok" : "lost" })}
          >
            {op.sensor === "lost" ? "Restore sensor" : "Drop sensor"}
          </button>
        </div>
      </OwnerOnly>
    </section>
  );
}

interface Learned {
  verified: number;
  demo: number;
  machine_type: string;
}

// "Learned from N repairs": verified repair outcomes on this kind of machine that now rank the next diagnosis
// (server/learn.py). Demo labels are counted apart and never shown as field evidence. Hidden until there is one.
function LearnedTag({ id, tick }: { id: string; tick: number }) {
  const [l, setL] = useState<Learned | null>(null);
  useEffect(() => {
    get<Learned>(`/api/machine/${id}/learned`)
      .then(setL)
      .catch(() => setL(null));
  }, [id, tick]);
  if (!l || l.verified + l.demo === 0) return null;
  const n = l.verified;
  return (
    <span
      className="tag learned"
      title={`verified repair outcomes on ${l.machine_type}s that rank the next diagnosis; demo ones are not field evidence`}
    >
      learned from {n} repair{n === 1 ? "" : "s"}
      {l.demo ? ` · ${l.demo} demo` : ""}
    </span>
  );
}
