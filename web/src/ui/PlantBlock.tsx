// In the machine panel: what this machine is linked to on the (SIMULATED) plant layout, what it stops
// downstream, and the rupees at risk alone and with what it stops. Every rupee figure comes from the backend
// (server/costs.py over data/sim/costs.json); this only displays it.
import type { Machine, Meta } from "../api";
import { factoryEdges, sharedWords } from "../scene/plant";
import { inr } from "../theme";

export function PlantBlock({
  m,
  meta,
  machines,
  whatIf,
  onWhatIf,
}: {
  m: Machine;
  meta: Meta;
  machines: Machine[];
  whatIf: boolean;
  onWhatIf?: (on: boolean) => void;
}) {
  const plant = meta.plant;
  const w = plant?.whatif[m.id];
  if (!plant || !w) return null;
  const name = (id: string) =>
    machines.find((x) => x.id === id)?.name ??
    Object.values(plant.factories).find((f) => id in f.utilities)?.utilities[id]?.label ??
    plant.kinds[Object.values(plant.factories).find((f) => id in f.utilities)?.utilities[id]?.kind ?? ""] ??
    id;
  const stops = w.stops_all.map((s) => name(s.id));
  const shared = sharedWords(w.shared, name);
  const role = Object.values(plant.factories).find((f) => m.id in f.machines)?.machines[m.id]?.role;
  const links = factoryEdges(plant, m.id).filter((e) => e.from === m.id || e.to === m.id).length;
  const withStops = m.cascade?.rupees_at_risk_with_stops ?? 0;
  return (
    <section className="plant-block small" aria-label="links and what it stops">
      <div className="row between">
        <b>On the line</b>
        <span className="muted">{plant.label}</span>
      </div>
      {role && <div className="muted">{role}</div>}
      {m.rupees_at_risk > 0 ? (
        <div>
          At risk, next 2 days: this machine <span className="mono">{inr(m.rupees_at_risk)}</span>
          {w.stops.length > 0 && (
            <>
              {" "}
              · with what it stops <span className="mono accent">{inr(withStops)}</span>
            </>
          )}
        </div>
      ) : (
        <div className="muted">Nothing at risk in the next 2 days on its readings.</div>
      )}
      <div>
        {stops.length ? (
          <>If it stops: {stops.join(" → ")} stop too.</>
        ) : (
          <>If it stops, nothing downstream stops with it.</>
        )}{" "}
        Breakdown estimate <span className="mono">{inr(w.alone_inr)}</span>
        {w.extra_idle_inr > 0 && (
          <>
            {" "}
            alone, <span className="mono">{inr(w.with_stops_inr)}</span> with what it stops (
            {w.extra_workers_idle} more workers idle for {w.downtime_h} h)
          </>
        )}
        .
      </div>
      {shared && <div>{shared[0].toUpperCase() + shared.slice(1)}.</div>}
      <div className="muted">{w.basis}</div>
      {onWhatIf && (
        <div className="row gap">
          <button
            className={`btn ghost ${whatIf ? "on" : ""}`}
            onClick={() => onWhatIf(!whatIf)}
            disabled={!links}
          >
            {whatIf ? "Hide what it stops" : "What if it stops?"}
          </button>
        </div>
      )}
    </section>
  );
}
