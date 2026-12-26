// A repair under way, and every time its plan broke: what went wrong, what the agent chose instead, why, and who
// chose (Granite or the fixed rules). Data: server/modules/replan.py, GET /api/repair-loop/plan. In the Demo mode
// drawer it stands under the "go wrong" buttons; on the machine's Repair tab it shows while a repair is open.
import { useEffect, useState, type ReactNode } from "react";
import { get } from "../api";

interface Option {
  name: string;
  facts: string;
  picked: boolean;
}
interface Change {
  n: number;
  what: "mechanic" | "part";
  happened: string;
  before: string;
  after: string | null;
  choosing: boolean;
  why: string | null;
  by: string | null;
  note: string | null;
  owner: string | null;
  options: Option[];
  ruled_out: { name: string; why: string }[];
}
interface Plan {
  decides: { by: "granite" | "rules"; text: string };
  case: string | null;
  label?: string;
  closed?: boolean;
  result?: string | null;
  now: { what: string; is: string; state: string }[];
  changes: Change[];
}

function ChangeCard({ c, open, who }: { c: Change; open: boolean; who: string }) {
  return (
    <details className="plan-change" open={open}>
      <summary>
        <b className="accent">{c.happened}</b>
        <span className="plan-swap">
          <s className="muted">{c.before}</s>{" "}
          {c.choosing ? (
            <span>
              {who} is choosing {c.what === "mechanic" ? "who comes instead" : "another dealer"}…
            </span>
          ) : (
            <b>{c.after}</b>
          )}
        </span>
      </summary>
      {c.why && (
        <p>
          <span className="muted">Why:</span> {c.why}
        </p>
      )}
      {c.by && (
        <p>
          <span className="muted">Chosen by:</span> {c.by}
          {c.note && <span className="muted">. {c.note}</span>}
        </p>
      )}
      <ul className="plan-options">
        {c.options.map((o) => (
          <li key={o.name} className={o.picked ? "picked" : ""}>
            <span role="img" aria-label={o.picked ? "chosen" : "possible"}>
              {o.picked ? "●" : "○"}
            </span>
            <span>
              {o.name}: {o.facts}
            </span>
          </li>
        ))}
        {c.ruled_out.map((o) => (
          <li key={`x${o.name}`} className="out">
            <span role="img" aria-label="not possible">
              ×
            </span>
            <span>
              {o.name}: {o.why}
            </span>
          </li>
        ))}
      </ul>
      {c.owner && <p className="muted">{c.owner}</p>}
    </details>
  );
}

/** `version` is the screen's own (state.version): the card is read again whenever anything changed.
 *  children stand in its place while there is no open repair; `always` keeps the card, also when it is closed. */
export function RepairPlan({
  machine,
  version,
  always = false,
  children = null,
}: {
  machine: string;
  version: number;
  always?: boolean;
  children?: ReactNode;
}) {
  const [p, setP] = useState<Plan | null>(null);
  const [again, setAgain] = useState(0);
  const choosing = !!p?.changes.some((c) => c.choosing);
  useEffect(() => {
    let on = true;
    get<Plan>(`/api/repair-loop/plan?machine=${encodeURIComponent(machine)}`)
      .then((r) => on && setP(r))
      .catch(() => undefined);
    return () => {
      on = false;
    };
  }, [machine, version, again]);
  useEffect(() => {
    if (!choosing) return;
    const t = setInterval(() => setAgain((n) => n + 1), 2000); // a lost socket must not leave "choosing" on screen
    return () => clearInterval(t);
  }, [choosing]);
  if (!p || !p.case || (p.closed && !always)) return <>{children}</>;
  return (
    <section className="plan" aria-live="polite">
      <div className="row between">
        <b>The repair plan</b>
        {p.label === "DEMO" && <span className="mono tiny">DEMO</span>}
      </div>
      <dl className="plan-now">
        {p.now.map((n) => (
          <div key={n.what}>
            <dt className="muted">{n.what}</dt>
            <dd>
              <b>{n.is}</b>
              <span className="muted">{n.state}</span>
            </dd>
          </div>
        ))}
      </dl>
      {p.result && <p>{p.result}</p>}
      {p.changes.map((c, i) => (
        <ChangeCard
          key={c.n}
          c={c}
          open={i === 0}
          who={p.decides.by === "granite" ? "Granite" : "The agent"}
        />
      ))}
      <p className="small muted">
        {p.decides.text}
        {p.label === "DEMO" && " The mechanics, the dealers and their stock are demo data."}
      </p>
    </section>
  );
}
