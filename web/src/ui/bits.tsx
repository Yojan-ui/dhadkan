// Small 2D pieces shared by the desktop overlay and phone mode.
import { useEffect, useRef, type ReactNode } from "react";
import { HISTORY, signIn, store, useVisitor, type Machine } from "../api";
import { C, ringCSS, ringFill, TWIN_HEX, twinState } from "../theme";

/** Same ring as on the 3D floor: fills clockwise toward this machine's alarm level. */
export function HealthRing({ m, size = 34 }: { m: Machine; size?: number }) {
  const r = size / 2 - 3,
    c = 2 * Math.PI * r,
    f = ringFill(m),
    learning = m.status === "learning";
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      aria-label={
        learning
          ? `learning its normal, ${Math.round(f * 100)}% done`
          : `${Math.round(f * 100)}% of alarm level`
      }
    >
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={C.track} strokeWidth={3} />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke={ringCSS(m)}
        strokeWidth={3}
        strokeDasharray={`${f * c} ${c}`}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
        strokeLinecap="butt"
      />
    </svg>
  );
}

export function Spectro2D({
  m,
  height = 110,
  hotBands = null,
}: {
  m: Machine;
  height?: number;
  hotBands?: [number, number] | null;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(
    () =>
      store.subscribe(() => {
        const cv = ref.current;
        if (!cv) return;
        const g = cv.getContext("2d");
        if (!g) return;
        const rows = store.spec[m.id] ?? [];
        const W = HISTORY,
          H = 64;
        const img = g.createImageData(W, H);
        const hot = hotBands
          ? Array.from({ length: H }, (_, i) => i >= hotBands[0] && i <= hotBands[1])
          : (m.band_z ?? []).map((z) => z > 3);
        for (let t = 0; t < W; t++) {
          const col = rows[rows.length - W + t];
          for (let f = 0; f < H; f++) {
            const v = col ? col[f] : 0;
            const i = ((H - 1 - f) * W + t) * 4;
            const [r, gg, b] = hot[f]
              ? [37 + v * 218, 36 + v * 70, 35]
              : [37 + v * 160, 39 + v * 158, 43 + v * 160];
            img.data[i] = r;
            img.data[i + 1] = gg;
            img.data[i + 2] = b;
            img.data[i + 3] = 255;
          }
        }
        g.putImageData(img, 0, 0);
      }),
    [m.id, m.band_z, hotBands],
  );
  return (
    <canvas
      ref={ref}
      width={HISTORY}
      height={64}
      className="spectro"
      style={{ height }}
      aria-label="live spectrogram"
    />
  );
}

/** The live score of the same 30 s as the spectrogram above it, against the machine's own alarm level. The scale is
 * fixed (0 to twice the alarm level), so the line never jumps when a loud moment scrolls in or out. */
export function ScoreTrace({ m, height = 34 }: { m: Machine; height?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const draw = () => {
      const cv = ref.current,
        g = cv?.getContext("2d");
      if (!cv || !g) return;
      const k = Math.min(2, window.devicePixelRatio || 1);
      const W = Math.round(cv.clientWidth * k),
        H = Math.round(height * k);
      if (!W) return;
      if (cv.width !== W || cv.height !== H) {
        cv.width = W;
        cv.height = H;
      }
      const v = store.score[m.id] ?? [];
      const x = (i: number) => ((HISTORY - v.length + i + 0.5) / HISTORY) * W; // the spectrogram's columns
      const y = (r: number) => H - 2 * k - (Math.min(2, Math.max(0, r)) / 2) * (H - 4 * k);
      g.clearRect(0, 0, W, H);
      if (v.length > 1) {
        const line = new Path2D();
        v.forEach((r, i) => (i ? line.lineTo(x(i), y(r)) : line.moveTo(x(i), y(r))));
        const area = new Path2D(line);
        area.lineTo(x(v.length - 1), H);
        area.lineTo(x(0), H);
        area.closePath();
        // grey under the alarm level, orange above it
        for (const [from, to, colour] of [
          [y(1), H, C.muted],
          [0, y(1), C.accent],
        ] as const) {
          g.save();
          g.beginPath();
          g.rect(0, from, W, to - from);
          g.clip();
          g.globalAlpha = 0.16;
          g.fillStyle = colour;
          g.fill(area);
          g.globalAlpha = 1;
          g.strokeStyle = colour === C.accent ? colour : C.ink;
          g.lineWidth = 1.3 * k;
          g.lineJoin = "round";
          g.stroke(line);
          g.restore();
        }
      }
      g.strokeStyle = C.accent;
      g.globalAlpha = 0.55;
      g.lineWidth = k;
      g.setLineDash([3 * k, 3 * k]);
      g.beginPath();
      g.moveTo(0, y(1));
      g.lineTo(W, y(1));
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = 1;
    };
    draw();
    return store.subscribe(draw);
  }, [m.id, height]);
  return (
    <canvas
      ref={ref}
      className="score-trace"
      style={{ height }}
      role="img"
      aria-label="live score over the last 30 seconds, against this machine's alarm level"
    />
  );
}

const TREND_DAYS = 14,
  DAY = 864e5;
/** The last 14 days in a thumbnail: each day's average against the machine's alarm level (dashed). */
export function Trend({ m, width = 58, height = 18 }: { m: Machine; width?: number; height?: number }) {
  const rows = m.history;
  if (!rows.length) return null;
  const end = Date.parse(rows[rows.length - 1].ts);
  const days: number[][] = Array.from({ length: TREND_DAYS }, () => []);
  for (const r of rows) days[Math.floor((end - Date.parse(r.ts)) / DAY)]?.push(r.risk);
  const pts = days
    .map((d, ago) => ({ ago, v: d.reduce((a, b) => a + b, 0) / d.length }))
    .filter((p) => days[p.ago].length) // a day without a reading leaves no point
    .reverse();
  if (pts.length < 4) return null;
  const lo = Math.min(0.6, ...pts.map((p) => p.v)),
    hi = Math.max(1.25, ...pts.map((p) => p.v));
  const x = (ago: number) => width - 4 - (ago / (TREND_DAYS - 1)) * (width - 6);
  const y = (v: number) => height - 3 - ((v - lo) / (hi - lo)) * (height - 6);
  const last = pts[pts.length - 1];
  return (
    <svg className="trend" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden>
      <title>the last 14 days against its alarm level (dashed)</title>
      <line x1={0} x2={width} y1={y(1)} y2={y(1)} stroke={C.muted} strokeDasharray="2 3" opacity={0.7} />
      <polyline
        points={pts.map((p) => `${x(p.ago).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}
        fill="none"
        stroke="#c9c3b8"
        strokeWidth={1.2}
        strokeLinejoin="round"
      />
      <circle cx={x(last.ago)} cy={y(last.v)} r={2.4} fill={TWIN_HEX[twinState(m)]} />
    </svg>
  );
}

/** A row of tabs. Arrow keys move between them (and do not reach the page's own arrow-key shortcuts). */
export function Tabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
}: {
  label: string;
  tabs: readonly (readonly [T, string])[];
  value: T;
  onChange: (v: T) => void;
}) {
  const at = tabs.findIndex(([k]) => k === value);
  return (
    <div
      className="tabs"
      role="tablist"
      aria-label={label}
      onKeyDown={(e) => {
        const dir = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!dir) return;
        e.preventDefault();
        e.stopPropagation();
        const next = (at + dir + tabs.length) % tabs.length;
        onChange(tabs[next][0]);
        (e.currentTarget.children[next] as HTMLElement).focus();
      }}
    >
      {tabs.map(([k, word]) => (
        <button
          key={k}
          type="button"
          role="tab"
          aria-selected={k === value}
          tabIndex={k === value ? 0 : -1}
          onClick={() => onChange(k)}
        >
          {word}
        </button>
      ))}
    </div>
  );
}

/** Buttons only the owner may press. A visitor of the public site sees why they are missing, and the way in. */
export function OwnerOnly({ children }: { children: ReactNode }) {
  if (!useVisitor()) return <>{children}</>;
  return (
    <div className="row gap small muted owner-only">
      Only the owner can use these.
      <button className="btn ghost" onClick={() => void signIn()}>
        I am the owner
      </button>
    </div>
  );
}
