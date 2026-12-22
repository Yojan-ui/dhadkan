// Overview panels. Measured values only: temperature and vibration show "no sensor" because these machines
// have none; RPM is the nameplate figure (assumption); sound risk is the reading against its own normal.
import { useEffect, useMemo, useState } from "react";
import { get, post } from "../api";
import { dayRange } from "../theme";
import { HEALTH_WORD, healthClass, ts, type CCState, type Detail, type Row } from "./data";
import { Bars, Dot, Lines, Panel } from "./ui";

type Key = "id" | "name" | "sound_risk" | "health" | "last_ts";
const ORDER: Record<string, number> = {
  urgent: 0,
  repair_soon: 1,
  inspect: 2,
  watch: 3,
  no_signal: 4,
  not_running: 4,
  learning: 5,
  normal: 6,
};

export function TelemetryTable({
  s,
  factory,
  selected,
  onPick,
  compact = false,
}: {
  s: CCState;
  factory: string;
  selected: string | null;
  onPick: (id: string) => void;
  compact?: boolean;
}) {
  const [q, setQ] = useState("");
  const [only, setOnly] = useState<"all" | "attention">("all");
  const [key, setKey] = useState<Key>("health");
  const [asc, setAsc] = useState(true);
  const rows = useMemo(() => {
    const f = s.machines.filter(
      (m) =>
        (factory === "all" || m.factory === factory) &&
        (only === "all" || !["normal", "learning"].includes(m.health)) &&
        `${m.id} ${m.name} ${m.type}`.toLowerCase().includes(q.toLowerCase()),
    );
    const v = (m: Row) =>
      key === "health" ? ORDER[m.health] : key === "sound_risk" ? (m.sound_risk ?? -9) : (m[key] ?? "");
    return [...f].sort((a, b) => (v(a) > v(b) ? 1 : v(a) < v(b) ? -1 : 0) * (asc ? 1 : -1));
  }, [s.machines, factory, only, q, key, asc]);
  const th = (k: Key, label: string) => (
    <th
      onClick={() => (k === key ? setAsc(!asc) : (setKey(k), setAsc(true)))}
      className={k === key ? "on" : ""}
    >
      {label}
      {k === key ? (asc ? " ▴" : " ▾") : ""}
    </th>
  );
  return (
    <Panel
      title="Machine telemetry"
      className="cc-tele"
      right={
        <span className="small muted">
          {rows.length}/{s.machines.length}
        </span>
      }
    >
      <div className="cc-tele-tools">
        <input
          placeholder="search id or name"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="search machines"
        />
        <select
          value={only}
          onChange={(e) => setOnly(e.target.value as "all" | "attention")}
          aria-label="filter"
        >
          <option value="all">all</option>
          <option value="attention">needs attention</option>
        </select>
      </div>
      <table className="cctab">
        <thead>
          <tr>
            {th("id", "ID")}
            {!compact && th("name", "Machine")}
            <th title="no temperature sensor on these machines">Temp</th>
            <th title="no vibration sensor on these machines">Vib</th>
            {th("sound_risk", "Sound")}
            <th title="nameplate speed (assumption), not measured">RPM*</th>
            {th("health", "Health")}
            {th("last_ts", "Last")}
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <tr key={m.id} className={`${m.id === selected ? "sel" : ""}`} onClick={() => onPick(m.id)}>
              <td className="mono">
                <Dot cls={m.sensor === "lost" || m.run === "stopped" ? "dim" : healthClass(m.health)} />
                {m.id}
                {m.live && (
                  <b className="live-badge">{m.live.source === "phone" ? "LIVE (phone)" : "LIVE"}</b>
                )}
                {compact && <div className="muted tiny">{m.name}</div>}
              </td>
              {!compact && <td>{m.name}</td>}
              <td className="mono muted">—</td>
              <td className="mono muted">—</td>
              <td
                className={`mono ${m.sound_risk != null && m.sound_risk >= 1 ? "crit" : m.sound_risk != null && m.sound_risk >= 0.8 ? "warn" : ""}`}
              >
                {m.sound_risk == null ? "—" : `${m.sound_risk.toFixed(2)}×`}
              </td>
              <td className="mono muted">{m.rpm ?? "—"}</td>
              <td className={healthClass(m.health)}>
                {m.run === "stopped" ? "Stopped" : m.sensor === "lost" ? "No signal" : HEALTH_WORD[m.health]}
              </td>
              <td className="mono muted tiny">{m.last_ts ? m.last_ts.slice(5).replace("T", " ") : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="tiny muted pad">
        Sound = latest reading against that machine&rsquo;s own alarm level (1.00× = at alarm). Temp / Vib: no
        sensor fitted. RPM* = nameplate (assumption). Readings: recorded clips replayed by the demo.
      </div>
    </Panel>
  );
}

export function Recs({
  s,
  onPick,
  onChanged,
  machine,
}: {
  s: CCState;
  onPick?: (id: string) => void;
  onChanged: () => void;
  machine?: string;
}) {
  const recs = s.recommendations.filter((r) => !machine || r.machine === machine);
  if (!recs.length)
    return <div className="small muted">Nothing recommended: every machine sounds like its normal.</div>;
  return (
    <div className="cc-recs">
      {recs.map((r) => {
        const appr = s.approvals.filter((a) => a.case_id === r.case && a.status === "requested");
        return (
          <article key={r.machine} className={`cc-rec ${healthClass(r.condition)}`}>
            <header onClick={() => onPick?.(r.machine)}>
              <b>{r.name}</b> <span className="mono muted">{r.machine}</span>
              <span className={`tag ${healthClass(r.condition)}`}>{HEALTH_WORD[r.condition]}</span>
            </header>
            <div className="small">{r.action}</div>
            <ul className="tiny muted">
              {r.evidence.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
            <div className="tiny">
              urgency <b>{r.urgency.replace(/_/g, " ")}</b> · confidence <b>{r.confidence}</b>
              {r.confidence_reasons.length > 0 && (
                <span className="muted"> ({r.confidence_reasons.join("; ")})</span>
              )}
            </div>
            {r.plan && (
              <div className="tiny muted">
                plan: priority {r.plan.priority}/{r.plan.of}, from {r.plan.earliest_day}, {r.plan.window},
                about {r.plan.expected_downtime_h} h down
              </div>
            )}
            <div className="tiny">
              approval needed: {r.approval_required.length ? r.approval_required.join(", ") : "none yet"}
            </div>
            {appr.map((a) => (
              <Approve key={a.id} a={a} onChanged={onChanged} />
            ))}
            <div className="tiny muted">{r.note}</div>
          </article>
        );
      })}
    </div>
  );
}

export function Approve({ a, onChanged }: { a: CCState["approvals"][number]; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const act = (decision: "approved" | "rejected") => {
    setBusy(true);
    post("/api/cc/decide", { approval_id: a.id, decision })
      .then(onChanged)
      .catch((e: unknown) => setErr(String(e)))
      .finally(() => setBusy(false));
  };
  return (
    <div className="cc-approve">
      <div className="small">
        <b>{a.kind === "production_stop" ? "Your decision" : "Approve?"}</b>{" "}
        <span className="mono muted">{a.case_id}</span> {a.summary}
      </div>
      {a.kind === "production_stop" && (
        <div className="tiny muted">Dhadkan cannot stop a machine; your answer is only recorded.</div>
      )}
      <div className="row gap">
        <button className="cc-btn pri" disabled={busy} onClick={() => act("approved")}>
          {a.kind === "production_stop" ? "I stopped it" : "Approve"}
        </button>
        <button className="cc-btn" disabled={busy} onClick={() => act("rejected")}>
          {a.kind === "production_stop" ? "Keep running" : "Not now"}
        </button>
        {err && <span className="tiny crit">{err}</span>}
      </div>
    </div>
  );
}

export function PerformanceChart({ s }: { s: CCState }) {
  const p = s.performance;
  return (
    <Panel
      title="Factory performance"
      right={<span className="tiny muted">share of cycles reported running</span>}
    >
      {p.per_machine.length === 0 && <div className="small muted">No reading cycle logged yet.</div>}
      <Bars
        rows={p.per_machine.map((m) => ({
          label: m.machine,
          value: m.running_share,
          cls: m.running_share < 0.9 ? "warn" : "ok",
        }))}
      />
      <Lines
        height={60}
        yMin={0}
        yMax={1}
        series={[{ values: p.trend.map((t) => t.flagged_share), cls: "warn" }]}
        refLabel="share flagged per day"
        refY={1}
      />
    </Panel>
  );
}

export function PredictChart({ s, selected }: { s: CCState; selected: string | null }) {
  const focus = selected ?? s.recommendations[0]?.machine ?? s.machines[0]?.id;
  const [d, setD] = useState<Detail | null>(null);
  useEffect(() => {
    if (!focus) return;
    let on = true;
    get<Detail>(`/api/cc/machine/${focus}`)
      .then((x) => on && setD(x))
      .catch(() => undefined);
    return () => {
      on = false;
    };
  }, [focus, s.version]);
  const vals = d?.trend.map((t) => t.risk) ?? [];
  const rep = d?.repairs ?? [];
  const markers = rep
    .map((r) => ({
      i: (d?.trend ?? []).findIndex((t) => new Date(t.ts).getTime() / 1000 >= r.done),
      label: `repair (${r.outcome})`,
    }))
    .filter((m) => m.i >= 0);
  const est = d?.health?.time_to_threshold;
  return (
    <Panel
      title={`Predictive maintenance · ${focus ?? ""}`}
      right={<span className="tiny muted">risk against its own normal</span>}
    >
      <Lines
        height={110}
        series={[{ values: vals, cls: "cy" }]}
        refY={1}
        refLabel="alarm"
        markers={markers}
      />
      <div className="tiny muted">
        {est
          ? est.status === "estimate"
            ? `Maintenance threshold: ${dayRange(est.low, est.high, " days")} (10-90% range; ${est.meaning}).`
            : est.status === "insufficient_data"
              ? `Time to threshold: not enough data (${est.reason ?? "too few readings"}).`
              : est.status === "no_trend"
                ? "No rising trend: no time-to-threshold estimate."
                : "At the maintenance threshold now."
          : "No estimate yet."}
      </div>
    </Panel>
  );
}

export function Pipeline({
  w,
  onPick,
  compact = false,
  vertical = false,
}: {
  w: CCState["workflows"][number];
  onPick?: (id: string) => void;
  compact?: boolean;
  /** one stage per row, full names and details (the machine panel and the overview) */
  vertical?: boolean;
}) {
  return (
    <ol
      className={`cc-pipe ${compact ? "compact" : ""} ${vertical ? "v" : ""}`}
      onClick={() => onPick?.(w.machine)}
    >
      {w.stages.map((st) => (
        <li key={st.stage} className={`p-${st.status}`} title={st.detail ?? st.error ?? ""}>
          <span className="pd" />
          <span className="pn">{st.stage}</span>
          <span className="pt mono">{st.status === "n/a" ? "—" : st.status}</span>
          <span className="pt mono muted">{st.at ? ts(st.at) : ""}</span>
          {st.detail && <span className="px tiny muted">{st.detail}</span>}
        </li>
      ))}
    </ol>
  );
}
