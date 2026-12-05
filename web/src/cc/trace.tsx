// The planner's trace for one case: event -> reasoning -> tool calls -> approval -> outcome, with tokens and
// rupees. Used by the command centre (AI Agents page) and the twin's agent dock. Data: server/brain.planner_trace.
import { inr } from "../theme";
import { ts, type PlannerCase, type PlannerTrace } from "./data";
import { engineWord } from "./engine";

export { engineWord };

export const rupees = (v: number) => (v > 0 && v < 1 ? `₹${v.toFixed(2)}` : inr(v));

const EVENT_WORD: Record<string, string> = {
  alarm: "alarm",
  health_change: "health changed",
  owner_reply: "owner replied",
  owner_voice_note: "voice note",
  owner_photo: "owner sent a photo",
  investigation_result: "investigation answered",
  mechanic_reply: "mechanic replied",
  mechanic_no_show: "mechanic did not come",
  part_out_of_stock: "part out of stock",
  network_restored: "network back",
  repair_done: "repair done",
  verify_result: "repair verified",
  daily_tick: "new day",
};

function GuardianLine({ checks }: { checks: { target: string; ok: boolean; reasons: string[] }[] }) {
  const refused = checks.filter((c) => !c.ok);
  if (refused.length === 0) return <div className="tiny mono">Guardian: {checks.length} checks passed</div>;
  return (
    <div className="tiny warn">
      Guardian refused {refused.map((c) => `${c.target} (${c.reasons.join("; ")})`).join(", ")} ·{" "}
      {checks.length - refused.length} passed
    </div>
  );
}

export function TraceCase({ c, compact = false }: { c: PlannerCase; compact?: boolean }) {
  const steps = compact ? c.steps.slice(-4) : c.steps;
  return (
    <div className="cc-trace">
      <div className="row between">
        <b className="small">
          {c.case === "-" ? "no case open yet" : c.case}{" "}
          {c.machine && c.machine !== c.case ? <span className="mono tiny muted">{c.machine}</span> : null}
        </b>
        <span className="tiny muted mono">
          {c.state ?? "—"} · {c.driver === "planner" ? "planner" : "fixed plan"} ·{" "}
          {c.tokens.toLocaleString("en-IN")} tokens · {rupees(c.cost_inr)}
        </span>
      </div>
      <ol className="cc-timeline">
        {steps.map((s) => (
          <li key={s.decision} className={`st-${s.status === "done" ? "completed" : s.status}`}>
            <span className="mono tiny muted">{ts(s.at)}</span>
            <b className="small">{EVENT_WORD[s.event] ?? s.event}</b>
            {s.said && <span className="small">“{s.said}”</span>}
            <span className={`st st-${s.status === "done" ? "completed" : "failed"}`}>
              {s.status.replace("_", " ")}
            </span>
            <span className="tiny muted mono">
              {engineWord(s.engine, s.model)} · {(s.input_tokens + s.output_tokens).toLocaleString("en-IN")}{" "}
              tok · {rupees(s.cost_inr)}
              {s.latency_ms != null ? ` · ${s.latency_ms} ms` : ""}
            </span>
            {s.reasoning && !compact && <div className="tiny muted">{s.reasoning}</div>}
            {s.tools.length > 0 && (
              <div className="tiny mono">
                {s.tools.map((t, i) => (
                  <div key={i} className={t.ok ? "" : "warn"}>
                    → {t.tool}
                    {t.summary ? `: ${t.summary}` : ""}
                  </div>
                ))}
              </div>
            )}
            {s.investigation && (
              <div className="tiny mono">
                asked: {s.investigation.asked ?? s.investigation.kind} → answered: {s.investigation.answered}{" "}
                → confidence {s.investigation.confidence_before?.toFixed(2)} →{" "}
                {s.investigation.confidence_after?.toFixed(2)}
              </div>
            )}
            {s.observed && s.observed.length > 0 && (
              <div className="tiny mono muted">fetched by code first: {s.observed.join(", ")}</div>
            )}
            {s.knowledge && s.knowledge.length > 0 && (
              <div className="tiny mono">KB: {s.knowledge.join(", ")}</div>
            )}
            {s.a2a?.map((a, i) => (
              <div key={`a2a${i}`} className="tiny mono">
                A2A {a.partner} (external, untrusted): {a.said}
              </div>
            ))}
            {s.guardian && s.guardian.length > 0 && <GuardianLine checks={s.guardian} />}
            {!s.grounding_ok && (
              <div className="tiny warn">
                {s.status === "guardian_rejected"
                  ? "reply refused by the Guardian (rules reply sent)"
                  : "reply rejected: a number no tool returned (rules reply sent)"}
              </div>
            )}
            {s.outcome && <div className="tiny">{s.outcome}</div>}
          </li>
        ))}
      </ol>
      {c.approvals.length > 0 && (
        <div className="tiny mono">
          approvals:{" "}
          {c.approvals
            .map(
              (a) =>
                `${a.kind} ${a.status}${a.decided_by ? ` by ${a.decided_by}` : ""}${a.channel ? ` (${a.channel})` : ""}`,
            )
            .join("; ")}
        </div>
      )}
      {!compact && c.actions.length > 0 && (
        <div className="tiny muted mono">
          actions: {c.actions.map((a) => `${a.kind} ${a.status}`).join("; ")}
        </div>
      )}
    </div>
  );
}

const LOOSE = new Set([
  "alarm",
  "owner_reply",
  "owner_voice_note",
  "owner_photo",
  "mechanic_reply",
  "mechanic_no_show",
]);

export function TraceList({ t }: { t: PlannerTrace | undefined }) {
  if (!t) return <p className="small muted">No planner yet.</p>;
  const cases = t.cases.filter((c) => c.case !== "-");
  // Steps on no case yet: the alarms, replies and voice notes the planner handled before a case opened
  // (routine health_change bookkeeping is left out here; /api/agent/trace has everything).
  const loose = t.cases.find((c) => c.case === "-");
  const looseSteps = (loose?.steps ?? []).filter((s) => LOOSE.has(s.event)).slice(-8);
  return (
    <>
      <p className="tiny muted">
        {t.note}. Models:{" "}
        {Object.entries(t.models)
          .map(([k, v]) => `${k} ${v}`)
          .join(" · ")}
        {t.pending_events ? ` · ${t.pending_events} events waiting` : ""}
      </p>
      {cases.map((c) => (
        <TraceCase key={c.case} c={c} />
      ))}
      {loose && looseSteps.length > 0 && <TraceCase c={{ ...loose, steps: looseSteps }} />}
      {cases.length === 0 && looseSteps.length === 0 && (
        <p className="small muted">No case has reached the planner yet.</p>
      )}
    </>
  );
}
