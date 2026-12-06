// Overview building blocks for a calm home screen: what needs attention first, the factory "now" panel
// shown when no machine is picked, small tabs, and a drawer that keeps the secondary charts out of the way.
// Same data as before (/api/cc/state); nothing here is computed beyond sorting and filtering.
import { useState, type ReactNode } from "react";
import { HEALTH_WORD, healthClass, type CCState, type Row } from "./data";
import { Approve, PerformanceChart, Pipeline, PredictChart, Recs } from "./panels";
import { Dot, Panel } from "./ui";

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
const statusWord = (m: Row) =>
  m.run === "stopped" ? "Stopped" : m.sensor === "lost" ? "No signal" : HEALTH_WORD[m.health];
const statusCls = (m: Row) => (m.sensor === "lost" || m.run === "stopped" ? "dim" : healthClass(m.health));
const needsAttention = (m: Row) =>
  !["normal", "learning"].includes(m.health) || m.run === "stopped" || m.sensor === "lost";
const risk = (v: number | null) => (v == null ? "—" : `${v.toFixed(2)}×`);

export function Tabs<K extends string>({
  tabs,
  on,
  onPick,
}: {
  tabs: readonly (readonly [K, string, number?])[];
  on: K;
  onPick: (k: K) => void;
}) {
  return (
    <div className="cc-tabs" role="tablist">
      {tabs.map(([k, label, n]) => (
        <button
          key={k}
          role="tab"
          aria-selected={on === k}
          className={on === k ? "on" : ""}
          onClick={() => onPick(k)}
        >
          {label}
          {n ? <span className="cc-tab-n">{n}</span> : null}
        </button>
      ))}
    </div>
  );
}

export function AttentionList({
  s,
  factory,
  selected,
  onPick,
  autoFocus,
  onAutoFocus,
}: {
  s: CCState;
  factory: string;
  selected: string | null;
  onPick: (id: string) => void;
  autoFocus: boolean;
  onAutoFocus: (on: boolean) => void;
}) {
  const [showAll, setShowAll] = useState(false);
  const inFactory = s.machines.filter((m) => factory === "all" || m.factory === factory);
  const hot = inFactory.filter(needsAttention).sort((a, b) => ORDER[a.health] - ORDER[b.health]);
  const calm = inFactory.filter((m) => !needsAttention(m));
  const waiting = new Set(s.approvals.filter((a) => a.status === "requested").map((a) => a.case_id));
  return (
    <Panel
      title="Needs attention"
      className="cc-att"
      right={<span className={`cc-count ${hot.length ? "warn" : "ok"}`}>{hot.length}</span>}
    >
      {hot.length === 0 && (
        <div className="cc-calm">
          <Dot cls="ok" />
          Every machine sounds like its own normal.
        </div>
      )}
      <ul className="cc-att-list">
        {hot.map((m) => {
          const r = s.recommendations.find((x) => x.machine === m.id);
          return (
            <li key={m.id}>
              <button
                className={`cc-att-card ${statusCls(m)} ${m.id === selected ? "sel" : ""}`}
                onClick={() => onPick(m.id)}
              >
                <span className={`cc-ring ${statusCls(m)}`} aria-hidden />
                <span className="cc-att-main">
                  <span className="cc-att-name">
                    <b>{m.name}</b> <span className="muted">factory {m.factory}</span>
                  </span>
                  <span className="cc-att-why">
                    <span className={statusCls(m)}>{statusWord(m)}</span> · sound{" "}
                    <span className="mono">{risk(m.sound_risk)}</span> its alarm
                  </span>
                  {r?.action && <span className="cc-att-act">{r.action}</span>}
                  {m.case && waiting.has(m.case) && (
                    <span className="cc-att-wait">Waiting for your decision</span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <button className="cc-all-h small" onClick={() => setShowAll(!showAll)} aria-expanded={showAll}>
        <span>{showAll ? "▾" : "▸"} Running normally</span>
        <span>{calm.length}</span>
      </button>
      {showAll && (
        <ul className="cc-all">
          {calm.map((m) => (
            <li key={m.id}>
              <button className={m.id === selected ? "sel" : ""} onClick={() => onPick(m.id)}>
                <Dot cls={statusCls(m)} />
                <span className="mono">{m.id}</span>
                <span className="cc-all-n">{m.name}</span>
                <span className="mono muted">{risk(m.sound_risk)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="cc-att-foot tiny muted">
        <label>
          <input type="checkbox" checked={autoFocus} onChange={(e) => onAutoFocus(e.target.checked)} /> fly to
          a machine when it turns urgent
        </label>
        <div>
          Sound × = latest reading against that machine&rsquo;s own alarm level. Readings are recorded clips
          replayed by the simulator.
        </div>
      </div>
    </Panel>
  );
}

const URG: Record<string, number> = {
  none: 0,
  monitor: 1,
  measure_again: 1,
  inspect: 2,
  maintenance: 3,
  urgent_owner_attention: 4,
};

/** The case that matters most: waiting for the owner first, then by urgency, then newest. */
export function topCase(s: CCState, machine?: string) {
  const waiting = new Set(s.approvals.filter((a) => a.status === "requested").map((a) => a.case_id));
  const pool = s.workflows.filter((w) => !machine || w.machine === machine);
  const open = pool.filter((x) => x.state !== "closed");
  return (
    [...open].sort(
      (a, b) =>
        Number(waiting.has(b.case)) - Number(waiting.has(a.case)) ||
        URG[b.urgency] - URG[a.urgency] ||
        b.opened - a.opened,
    )[0] ?? pool[0]
  );
}

export function CaseTrace({
  s,
  machine,
  onPick,
}: {
  s: CCState;
  machine?: string;
  onPick?: (id: string) => void;
}) {
  const w = topCase(s, machine);
  if (!w)
    return (
      <div className="small muted">
        No anomaly has opened a case{machine ? " on this machine" : ""}. The observation agent is watching
        every reading.
      </div>
    );
  const name = s.machines.find((m) => m.id === w.machine)?.name ?? w.machine;
  return (
    <div className="cc-case">
      <div className="small">
        <b>{name}</b> <span className="mono muted">{w.machine}</span> · case{" "}
        <span className="mono">{w.case}</span>
      </div>
      <div className="tiny muted">
        {w.urgency.replace(/_/g, " ")} · {w.state}
        {w.outcome ? ` · ${w.outcome}` : ""}
      </div>
      <Pipeline w={w} onPick={onPick} vertical />
    </div>
  );
}

/** Right column when no machine is picked: decisions first, then what the agents are doing. */
export function FactoryNow({
  s,
  onPick,
  onChanged,
}: {
  s: CCState;
  onPick: (id: string) => void;
  onChanged: () => void;
}) {
  const pending = s.approvals.filter((a) => a.status === "requested");
  const open = s.workflows.filter((w) => w.state !== "closed");
  return (
    <div className="cc-now">
      <Panel
        title="Waiting for you"
        right={<span className={`cc-count ${pending.length ? "warn" : ""}`}>{pending.length}</span>}
      >
        {pending.length === 0 ? (
          <div className="small muted">Nothing to decide right now.</div>
        ) : (
          pending.map((a) => <Approve key={a.id} a={a} onChanged={onChanged} />)
        )}
      </Panel>
      <Panel
        title="Agent at work"
        right={
          <span className="tiny muted">
            {open.length} open case{open.length === 1 ? "" : "s"}
          </span>
        }
      >
        <CaseTrace s={s} onPick={onPick} />
      </Panel>
      <Panel title="Recommendations">
        <Recs s={s} onPick={onPick} onChanged={onChanged} />
      </Panel>
    </div>
  );
}

type DrawerTab = "trend" | "perf";

/** Secondary charts, closed by default so the 3D factory gets the room. */
export function MoreDrawer({ s, selected }: { s: CCState; selected: string | null }) {
  const [open, setOpen] = useState<DrawerTab | null>(null);
  const pick = (k: DrawerTab) => setOpen(open === k ? null : k);
  const tabs: [DrawerTab, string][] = [
    ["trend", `Risk trend · ${selected ?? s.recommendations[0]?.machine ?? "factory"}`],
    ["perf", "Factory performance"],
  ];
  let body: ReactNode = null;
  if (open === "trend") body = <PredictChart s={s} selected={selected} />;
  if (open === "perf") body = <PerformanceChart s={s} />;
  return (
    <div className={`cc-drawer ${open ? "open" : ""}`}>
      <div className="cc-drawer-bar">
        {tabs.map(([k, label]) => (
          <button
            key={k}
            className={open === k ? "on" : ""}
            onClick={() => pick(k)}
            aria-expanded={open === k}
          >
            {open === k ? "▾" : "▸"} {label}
          </button>
        ))}
        {open && (
          <button className="cc-drawer-x" onClick={() => setOpen(null)}>
            Hide
          </button>
        )}
      </div>
      {body && <div className="cc-drawer-b">{body}</div>}
    </div>
  );
}
