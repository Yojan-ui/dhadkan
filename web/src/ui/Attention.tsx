// Every machine, grouped by what it needs: alert, watch, stopped, then the quiet ones folded away. The laptop's
// left column and the phone's list are the same groups in the same order. Click a row to fly to it.
import type { Alert, Factory, Machine, Message, Meta, State } from "../api";
import { dayRange, fmtClock, inr } from "../theme";
import { HealthRing, Trend } from "./bits";
import { alertWord } from "./Diagnosis";

const RANK: Record<string, number> = { alarm: 0, early_match: 0, watch: 1, ok: 2, learning: 2, no_data: 3 };
const FAULT: Record<string, string> = {
  bearing: "bearing",
  imbalance: "imbalance",
  loose_belt: "loose belt",
  clog: "clogging",
};

/** One line, the way the mechanic would put it. */
export function shortReason(m: Machine) {
  const fault =
    m.fault_name?.en.toLowerCase() ?? (m.known_fault ? (FAULT[m.known_fault] ?? m.known_fault) : null);
  const pct = Math.round((m.risk3 ?? 0) * 100);
  const op = m.operating;
  const sim = op?.simulated ? " (demo)" : "";
  if (op?.running === false) return `Stopped${sim}`;
  if (op?.sensor === "lost") return `No signal since ${fmtClock(op.last_ts)}${sim}`;
  switch (m.status) {
    case "alarm":
      return fault ? `Past its alarm, ${fault} sound` : `Past its alarm (${pct}%)`;
    case "early_match":
      return `Sounds like ${m.registry?.from_area ?? "another shed"}'s ${(m.registry?.fault ?? "fault").replace("_", " ")} fault`;
    case "watch":
      return m.days_rising > 1 ? `Near its alarm, worse ${m.days_rising} days` : `Near its alarm (${pct}%)`;
    case "learning":
      return `Learning its normal · day ${m.learning?.day ?? "?"} of ${m.learning?.of ?? "?"}`;
    case "no_data":
      return "No reading yet";
    default:
      return "Running normally";
  }
}

export function daysShort(m: Machine) {
  const f = m.forecast;
  if (!f) return "";
  if (f.status === "estimate") return dayRange(f.low, f.high);
  if (f.status === "at_fault_level") return "now";
  return "";
}

const offline = (m: Machine) => m.operating?.running === false || m.operating?.sensor === "lost";
const rank = (m: Machine) => (offline(m) ? 1.5 : RANK[m.status]);

/** Worst state first, then a fixed order (shed, then machine). Sorting by the live risk or rupees made rows
 * swap places on almost every reading, which looked like the list was flickering. */
export function sortByAttention(ms: Machine[]) {
  return [...ms].sort(
    (a, b) => rank(a) - rank(b) || a.factory.localeCompare(b.factory) || a.id.localeCompare(b.id),
  );
}

type GroupKey = "alert" | "watch" | "offline" | "normal" | "learning" | "no_data";
/** The words are the top bar's and the 3D legend's, so one state has one name everywhere. */
const GROUPS: { key: GroupKey; title: string; quiet?: boolean }[] = [
  { key: "alert", title: "Alert" },
  { key: "watch", title: "Watch" },
  { key: "offline", title: "Stopped or no signal" },
  { key: "normal", title: "Normal", quiet: true },
  { key: "learning", title: "Learning", quiet: true },
  { key: "no_data", title: "No reading yet", quiet: true },
];

export function groupOf(m: Machine): GroupKey {
  if (offline(m)) return "offline";
  if (m.status === "alarm" || m.status === "early_match") return "alert";
  if (m.status === "ok") return "normal";
  return m.status;
}

/** What the owner has been told, in a few words; the whole sentence is the row's tooltip. */
function told(alert: Alert | undefined, open: Message | undefined): { text: string; ask?: boolean } | null {
  if (alert?.choice) return { text: `Owner replied ${alert.reply}` };
  if (open) return { text: "Waiting for the owner", ask: true };
  if (!alert) return null;
  if (alert.status === "sent") return { text: "WhatsApp sent, no reply yet", ask: true };
  if (alert.status === "queued") return { text: "WhatsApp waiting for network" };
  return { text: "WhatsApp not sent" };
}

function Row({
  m,
  factory,
  open,
  alert,
  on,
  hover,
  onPick,
  onHover,
}: {
  m: Machine;
  factory: Factory | undefined;
  open: Message | undefined;
  alert: Alert | undefined;
  on: boolean;
  hover: boolean;
  onPick: () => void;
  onHover?: (on: boolean) => void;
}) {
  const note = told(alert, open);
  const days = daysShort(m);
  const trend = groupOf(m) === "alert" || groupOf(m) === "watch"; // the quiet ones stay quiet
  return (
    <li>
      <button
        className={`arow ${on ? "on" : ""} ${hover ? "hover" : ""}`}
        aria-current={on || undefined}
        onClick={onPick}
        onPointerEnter={onHover && (() => onHover(true))}
        onPointerLeave={onHover && (() => onHover(false))}
      >
        <HealthRing m={m} size={28} />
        <span className="arow-main">
          <span className="arow-name">
            <b>{m.name}</b> <span className="muted">{factory?.name.split(" ")[0]}</span>
            {trend && <Trend m={m} />}
          </span>
          <span className="arow-why">{shortReason(m)}</span>
          {note && (
            <span
              className={`arow-note ${note.ask ? "ask" : ""}`}
              title={alert ? `WhatsApp ${alertWord(alert)}` : undefined}
            >
              {note.text}
            </span>
          )}
        </span>
        {(days || m.rupees_at_risk > 0) && (
          <span className="arow-num mono">
            {days && <span>{days}</span>}
            {m.rupees_at_risk > 0 && <span className="accent">{inr(m.rupees_at_risk)}</span>}
          </span>
        )}
      </button>
    </li>
  );
}

export function MachineGroups({
  state,
  meta,
  machines,
  selected = null,
  hover = null,
  onPick,
  onHover,
}: {
  state: State;
  meta: Meta;
  machines: Machine[];
  selected?: string | null;
  hover?: string | null;
  onPick: (id: string) => void;
  onHover?: (id: string | null) => void;
}) {
  const sorted = sortByAttention(machines);
  const rows = (ms: Machine[]) => (
    <ul className="alist">
      {ms.map((m) => (
        <Row
          key={m.id}
          m={m}
          factory={meta.factories.find((f) => f.id === m.factory)}
          open={state.messages.find((x) => x.machine === m.id && x.approved === null)}
          alert={state.alerts.find((a) => a.machine === m.id && a.kind === "alert")}
          on={m.id === selected}
          hover={m.id === hover}
          onPick={() => onPick(m.id)}
          onHover={onHover && ((on) => onHover(on ? m.id : null))}
        />
      ))}
    </ul>
  );
  const groups = GROUPS.map((g) => ({ ...g, ms: sorted.filter((m) => groupOf(m) === g.key) })).filter(
    (g) => g.ms.length > 0,
  );
  return (
    <>
      {state.tick < 0 ? (
        <p className="small muted pad">
          {state.demo.on || state.replay.on ? (
            "The demo is starting. The first readings will show here in a moment."
          ) : (
            <>
              No readings yet. Open <b>Demo mode</b> and press Start.
            </>
          )}
        </p>
      ) : (
        groups.every((g) => g.quiet) && (
          <p className="small muted pad">Nothing needs attention. No machine is near its alarm level.</p>
        )
      )}
      {groups.map((g) => {
        const head = (
          <>
            <i className={`kdot kdot-${g.key}`} aria-hidden />
            {g.title} <span className="mono">{g.ms.length}</span>
          </>
        );
        return g.quiet ? (
          <details key={g.key} className="agroup">
            <summary className="agroup-head">{head}</summary>
            {rows(g.ms)}
          </details>
        ) : (
          <section key={g.key} className="agroup" aria-label={g.title}>
            <h3 className="agroup-head">{head}</h3>
            {rows(g.ms)}
          </section>
        );
      })}
    </>
  );
}

/** One savings report per factory, by name. */
export function SavingsLinks({ meta }: { meta: Meta }) {
  return (
    <div className="savings small">
      <span className="muted">Savings reports (PDF)</span>
      <span className="savings-row">
        {meta.factories.map((f) => (
          <a key={f.id} href={`/api/report/${f.id}.pdf`} target="_blank" rel="noreferrer" title={f.name}>
            {f.name.split(" ")[0]}
          </a>
        ))}
      </span>
    </div>
  );
}

export function Attention(props: {
  state: State;
  meta: Meta;
  machines: Machine[];
  selected: string | null;
  hover: string | null;
  onPick: (id: string) => void;
  onHover: (id: string | null) => void;
}) {
  const { state, meta } = props;
  return (
    <aside className="attention" aria-label="needs attention">
      <h2 className="col-head">Needs attention</h2>
      <div className="attention-list">
        <MachineGroups {...props} />
      </div>
      <div className="col-foot small">
        {!state.link.up && (
          <div className="accent">Shed offline: {state.link.pending} fingerprint(s) waiting</div>
        )}
        <SavingsLinks meta={meta} />
      </div>
    </aside>
  );
}
