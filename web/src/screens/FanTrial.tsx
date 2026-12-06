// The fan trial (/record/trial): a measured test of the phone check on a real table fan. Learn its normal
// (3 checks), 5 healthy checks, then a coin taped to one blade and 5 more checks. The counts come from the
// server's stored checks only; `.\dev.ps1 fan-trial <id>` writes them to docs/FAN_TRIAL.md.
import { useCallback, useEffect, useState } from "react";
import { get, post } from "../api";
import { CheckPanel } from "./PhoneCheck";
import { useMachines, usePwa } from "./usePhoneCheck";
import "./phone.css";

const N = 5;
interface TrialSummary {
  trial: string;
  learn: number;
  healthy: { n: number; flagged: number; risks: number[] };
  coin: { n: number; flagged: number; risks: number[] };
  catch_rate: string | null;
  false_alarms: string | null;
  accel_rate_hz: number[];
}

function trialId(fresh = false): string {
  const k = "dhadkan.trial";
  try {
    let id = localStorage.getItem(k);
    if (!id || fresh) {
      id = "fan-" + new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
      localStorage.setItem(k, id);
    }
    return id;
  } catch {
    return "fan-" + Date.now();
  }
}

const STEP = {
  learn:
    "Fan on at a fixed speed, nothing on the blades. Phone on the fan's base, same spot each time. 3 checks learn its normal.",
  healthy: `Still healthy, same speed, same spot. ${N} checks.`,
  coin: `Switch the fan off, tape a coin to one blade, switch it on at the same speed. ${N} checks.`,
  done: "Done. On the laptop run the command below to write docs/FAN_TRIAL.md.",
} as const;

export function FanTrialScreen() {
  usePwa();
  const { list, reload } = useMachines();
  const [machine, setMachine] = useState(() => new URLSearchParams(window.location.search).get("m") ?? "");
  const [id, setId] = useState(() => trialId());
  const [sum, setSum] = useState<TrialSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(
    () =>
      get<TrialSummary>(`/api/phone/trial/${id}`)
        .then(setSum)
        .catch((e) => setError(String((e as Error).message))),
    [id],
  );
  useEffect(() => {
    void refresh();
  }, [refresh]);

  const m = list.find((x) => x.id === machine);
  const learned = m?.phone && m.state === "monitoring";
  const phase: keyof typeof STEP = !learned
    ? "learn"
    : (sum?.healthy.n ?? 0) < N
      ? "healthy"
      : (sum?.coin.n ?? 0) < N
        ? "coin"
        : "done";
  const n =
    phase === "healthy" ? (sum?.healthy.n ?? 0) : phase === "coin" ? (sum?.coin.n ?? 0) : (sum?.learn ?? 0);

  const addFan = async () => {
    try {
      const f = list[0]?.factory ?? "A";
      const spec = await post<{ id: string }>("/api/ingest/live/machine", {
        factory: f,
        name: "Table fan",
        mtype: "fan",
        hp: 0.05,
      });
      await reload();
      setMachine(spec.id);
    } catch (e) {
      setError(String((e as Error).message));
    }
  };

  return (
    <main className="ph">
      <header className="ph-top">
        <b>Fan trial</b>
        <span className="ph-badge">LIVE (phone)</span>
        <button className="ph-lang" onClick={() => setId(trialId(true))}>
          New trial
        </button>
      </header>
      {error && <p className="ph-warn">{error}</p>}
      <section className="ph-card">
        <label className="ph-muted">Machine (a real table fan)</label>
        <select value={machine} onChange={(e) => setMachine(e.target.value)}>
          <option value="">Pick the fan</option>
          {list
            .filter((x) => !x.recorder)
            .map((x) => (
              <option key={x.id} value={x.id}>
                {x.name} ({x.id}){x.phone ? " · LIVE (phone)" : ""}
              </option>
            ))}
        </select>
        <button className="ph-link" onClick={addFan}>
          + Add a "Table fan" machine
        </button>
        <p className="ph-muted">Trial {id}</p>
      </section>
      {machine && (
        <section className="ph-card">
          <p className="ph-status">
            Step: {phase}
            {phase !== "done" && phase !== "learn" ? ` · ${n} of ${N}` : ""}
          </p>
          <p className="ph-place">{STEP[phase]}</p>
          {phase === "done" && <code className="ph-code">.\dev.ps1 fan-trial {id}</code>}
        </section>
      )}
      {machine && phase !== "done" && (
        <CheckPanel
          key={`${machine}-${phase}`}
          machine={machine}
          lang="en"
          trial={{ id, phase, n }}
          onDone={() => void Promise.all([refresh(), reload()])}
        />
      )}
      {sum && (sum.healthy.n > 0 || sum.coin.n > 0) && (
        <section className="ph-card">
          <table className="ph-table">
            <thead>
              <tr>
                <th />
                <th>checks</th>
                <th>flagged</th>
                <th>scores (1.0 = alarm level)</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>healthy</td>
                <td>{sum.healthy.n}</td>
                <td>{sum.healthy.flagged}</td>
                <td className="mono">{sum.healthy.risks.map((r) => r.toFixed(2)).join(" ")}</td>
              </tr>
              <tr>
                <td>coin</td>
                <td>{sum.coin.n}</td>
                <td>{sum.coin.flagged}</td>
                <td className="mono">{sum.coin.risks.map((r) => r.toFixed(2)).join(" ")}</td>
              </tr>
            </tbody>
          </table>
          <p className="ph-muted">
            Caught: {sum.catch_rate ?? "not run"} · false alarms: {sum.false_alarms ?? "not run"}
            {sum.accel_rate_hz.length ? ` · accelerometer ${sum.accel_rate_hz.join(", ")} Hz` : ""}
          </p>
        </section>
      )}
    </main>
  );
}
