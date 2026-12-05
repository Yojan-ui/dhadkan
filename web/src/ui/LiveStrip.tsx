// A live strip for one machine (the X-ray view): the spectrogram from the frame stream (Spectro2D, the same
// one the machine panel shows), its score against its own alarm line over the last 60 s, and whether it is
// running, stopped or has lost its sensor. Only live values; no frame, no line.
import { useEffect, useRef } from "react";
import { store, useFrame, type Machine } from "../api";
import { C, pct, twinWords } from "../theme";
import { Spectro2D } from "./bits";

const N = 120; // 60 s at 2 frames a second
const TOP = 1.6; // the chart's top, in multiples of the alarm level (more when the score goes higher)

/** The machine's score (score / own alarm level) for each frame since this strip opened, newest last. */
function useScoreLine(id: string, draw: (vals: number[]) => void) {
  const vals = useRef<number[]>([]);
  const last = useRef(0);
  useEffect(() => {
    vals.current = [];
    return store.subscribe(() => {
      if (store.frameAt === last.current) return; // a state update, not a new frame
      last.current = store.frameAt;
      const r = store.frame[id]?.risk;
      vals.current.push(r ?? NaN);
      if (vals.current.length > N) vals.current.shift();
      draw(vals.current);
    });
  }, [id, draw]);
}

export function ScoreStrip({ id, height = 46 }: { id: string; height?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const draw = useRef((v: number[]) => {
    const cv = ref.current;
    const g = cv?.getContext("2d");
    if (!cv || !g) return;
    const W = cv.width,
      H = cv.height;
    g.clearRect(0, 0, W, H);
    const top = Math.max(TOP, ...v.filter((r) => !Number.isNaN(r)).map((r) => r * 1.1));
    const y = (r: number) => H - (Math.min(top, Math.max(0, r)) / top) * H;
    g.strokeStyle = C.accent;
    g.setLineDash([3, 3]);
    g.beginPath();
    g.moveTo(0, y(1));
    g.lineTo(W, y(1));
    g.stroke();
    g.setLineDash([]);
    g.strokeStyle = "#C9C6C0";
    g.lineWidth = 1.2;
    g.beginPath();
    let pen = false;
    v.forEach((r, i) => {
      const x = W - (v.length - 1 - i) * (W / (N - 1));
      if (Number.isNaN(r)) {
        pen = false;
        return;
      }
      if (pen) g.lineTo(x, y(r));
      else g.moveTo(x, y(r));
      pen = true;
    });
    g.stroke();
  }).current;
  useScoreLine(id, draw);
  return (
    <canvas
      ref={ref}
      width={240}
      height={60}
      className="score-strip"
      style={{ height }}
      aria-label="score against its alarm level, last 60 seconds"
    />
  );
}

export function LiveStrip({ m }: { m: Machine }) {
  useEffect(() => {
    store.prefill(m.id);
  }, [m.id]);
  const f = useFrame()[m.id];
  const op = m.operating;
  const run =
    op?.sensor === "lost" ? "sensor lost" : op?.running === false ? "stopped" : f ? "running" : "no reading";
  return (
    <section className="live-strip" aria-label="live strip">
      <div className="row between small">
        <b>Live</b>
        <span className={`mono ${run === "running" ? "" : "muted"}`}>
          {run} · {f ? `${pct(f.risk)} of alarm` : "no reading"}
        </span>
      </div>
      <Spectro2D m={m} height={56} />
      <ScoreStrip id={m.id} />
      <div className="small muted">score vs its own alarm line (dashed), last 60 s · {twinWords(m)}</div>
    </section>
  );
}
