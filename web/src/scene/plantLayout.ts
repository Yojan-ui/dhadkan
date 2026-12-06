// Where the simulated plant's utilities stand around each shed, and how its links (power, air, water,
// material) run between them and the machines. The links themselves come from /api/plant (data/sim/plant.json,
// SIMULATED); this file only places them. Overhead runs climb to a rack height per kind, travel along x then
// z, and drop to the far end, so parallel cables and pipes read like a real pipe rack. Material runs along
// the floor as a lane of moving chevrons.
import * as THREE from "three";
import type { LinkKind, Machine, Plant, PlantEdge, Shape } from "../api";
import { SHED, TOP, shedCenter, type Part } from "./layout";

const { w, d } = SHED;

/** Utility positions on the floor, relative to the shed's centre (outside = behind the back wall). */
export const UTIL_AT: Record<string, [number, number]> = {
  transformer: [-1.9, -d / 2 - 1.35],
  db: [-w / 2 + 0.16, -0.2], // the panel already drawn on the side wall
  compressor: [1.85, -d / 2 - 1.2],
  intake: [1.85, -d / 2 - 1.2], // the flour mill has no compressor; grain comes in there
  tank: [0.15, -d / 2 - 1.45],
  dispatch: [0, d / 2 - 0.42],
};
/** Height a link attaches at on each utility. */
const UTIL_Y: Record<string, number> = {
  transformer: 1.05,
  db: 0.95,
  compressor: 0.7,
  intake: 1.0,
  tank: 2.05,
  dispatch: 0.35,
};
/** Rack height and sideways offset of each kind of overhead run. */
const RACK: Record<Exclude<LinkKind, "material">, { y: number; off: number; r: number }> = {
  power: { y: 2.02, off: -0.07, r: 0.022 },
  air: { y: 1.78, off: 0.05, r: 0.032 },
  water: { y: 1.58, off: 0.12, r: 0.04 },
  standby: { y: 1.4, off: 0.18, r: 0.012 },
};

export const KIND_COLOUR: Record<LinkKind, string> = {
  power: "#B59A45", // muted brass: the estate's only yellow is the crane and the hazard lines
  air: "#A39A8C", // compressed air: warm grey (no blue anywhere on the floor)
  water: "#6F8C7A", // water: sage, like a painted pipe band
  material: "#B9B4AA",
  standby: "#6E7279",
};
export const KIND_WORD: Record<LinkKind, string> = {
  power: "power",
  air: "air",
  water: "water",
  material: "product flow",
  standby: "standby",
};

export function utilPoint(name: string, fi: number, n: number) {
  const c = shedCenter(fi, n);
  const [x, z] = UTIL_AT[name] ?? [0, 0];
  return new THREE.Vector3(c.x + x, UTIL_Y[name] ?? 0.5, c.z + z);
}

function endPoint(
  id: string,
  fi: number,
  n: number,
  pos: Record<string, THREE.Vector3>,
  shapes: Record<string, Shape>,
) {
  const p = pos[id];
  if (p) return p.clone().setY(p.y + TOP[shapes[id] ?? "pump"] * 0.72);
  return utilPoint(id, fi, n);
}

export interface Seg {
  a: THREE.Vector3;
  b: THREE.Vector3;
  r: number;
  flat: boolean;
}
export interface Run {
  edge: PlantEdge;
  factory: string;
  segs: Seg[];
  /** a point to pin a label on (the middle of the longest overhead leg) */
  mid: THREE.Vector3;
}

/** Every link of every factory as straight segments in world space. */
export function plantRuns(
  plant: Plant,
  factories: { id: string }[],
  machines: Machine[],
  pos: Record<string, THREE.Vector3>,
): Run[] {
  const shapes = Object.fromEntries(machines.map((m) => [m.id, m.shape]));
  const n = factories.length;
  const runs: Run[] = [];
  factories.forEach((f, fi) => {
    const pf = plant.factories[f.id];
    if (!pf) return;
    pf.edges.forEach((e, k) => {
      if (!pos[e.from] && !(e.from in UTIL_AT)) return; // a machine this layout does not draw
      if (!pos[e.to] && !(e.to in UTIL_AT)) return;
      const a = endPoint(e.from, fi, n, pos, shapes);
      const b = endPoint(e.to, fi, n, pos, shapes);
      if (e.kind === "material") {
        const y = 0.135;
        const a0 = a.clone().setY(y);
        const b0 = b.clone().setY(y);
        const corner = new THREE.Vector3(b0.x, y, a0.z);
        const segs: Seg[] = [
          { a: a0, b: corner, r: 0.1, flat: true },
          { a: corner, b: b0, r: 0.1, flat: true },
        ].filter((s) => s.a.distanceTo(s.b) > 0.02);
        runs.push({ edge: e, factory: f.id, segs, mid: corner.clone().setY(0.3) });
        return;
      }
      const rk = RACK[e.kind];
      const off = rk.off + (k % 3) * 0.025; // two runs of one kind side by side, not on top of each other
      const y = rk.y;
      const pts = [
        a,
        new THREE.Vector3(a.x + off, y, a.z),
        new THREE.Vector3(b.x + off, y, a.z + off),
        new THREE.Vector3(b.x + off, y, b.z + off),
        b,
      ];
      const segs: Seg[] = [];
      for (let i = 0; i < pts.length - 1; i++)
        if (pts[i].distanceTo(pts[i + 1]) > 0.02)
          segs.push({ a: pts[i], b: pts[i + 1], r: rk.r, flat: false });
      const longest =
        segs.slice(1, -1).sort((p, q) => q.a.distanceTo(q.b) - p.a.distanceTo(p.b))[0] ?? segs[0];
      runs.push({
        edge: e,
        factory: f.id,
        segs,
        mid: longest ? longest.a.clone().add(longest.b).multiplyScalar(0.5) : a.clone(),
      });
    });
  });
  return runs;
}

const UP = new THREE.Vector3(0, 1, 0);
const _q = new THREE.Quaternion();
const _basis = new THREE.Matrix4();
/** A unit cylinder (along y) stretched from a to b. A flat one (a floor lane) lies with its width level. */
export function segMatrix(s: Seg, out = new THREE.Matrix4()) {
  const dir = s.b.clone().sub(s.a);
  const len = dir.length();
  dir.normalize();
  const x = new THREE.Vector3().crossVectors(dir, UP);
  if (x.lengthSq() < 1e-6) x.set(1, 0, 0);
  x.normalize();
  const z = new THREE.Vector3().crossVectors(x, dir).normalize();
  _q.setFromRotationMatrix(_basis.makeBasis(x, dir, z));
  return out.compose(
    s.a.clone().add(s.b).multiplyScalar(0.5),
    _q,
    new THREE.Vector3(s.r * 2, len, s.flat ? 0.006 : s.r * 2),
  );
}

// ---------------------------------------------------------------- utility equipment (scenery, not monitored)
const H = Math.PI / 2;
type UPart = Omit<Part, "c"> & { col: string; glow?: boolean };
export const UTIL_PARTS: Record<string, UPart[]> = {
  transformer: [
    { g: "box", p: [0, 0.08, 0], s: [1.15, 0.16, 0.95], col: "#3A3C40" }, // plinth
    { g: "box", p: [0, 0.52, 0], s: [0.62, 0.72, 0.46], col: "#56605A" }, // tank
    ...[-0.36, 0.36].flatMap((x) =>
      [-0.12, 0, 0.12].map((z) => ({
        g: "box" as const,
        p: [x, 0.5, z] as [number, number, number],
        s: [0.1, 0.6, 0.025] as [number, number, number],
        col: "#4A524D",
      })),
    ), // cooling fins
    ...[-0.18, 0, 0.18].map((x) => ({
      g: "cyl" as const,
      p: [x, 0.98, 0] as [number, number, number],
      s: [0.06, 0.22, 0.06] as [number, number, number],
      col: "#B8B2A6",
    })), // bushings
    ...[-0.55, 0.55].flatMap((x) =>
      [-0.45, 0.45].map((z) => ({
        g: "box" as const,
        p: [x, 0.42, z] as [number, number, number],
        s: [0.04, 0.68, 0.04] as [number, number, number],
        col: "#4B4F55",
      })),
    ), // fence posts
    { g: "box", p: [0, 0.62, 0.45], s: [1.1, 0.025, 0.02], col: "#4B4F55" },
    { g: "box", p: [0, 0.36, 0.45], s: [1.1, 0.025, 0.02], col: "#4B4F55" },
    { g: "box", p: [0, 0.62, -0.45], s: [1.1, 0.025, 0.02], col: "#4B4F55" },
    { g: "box", p: [0.22, 0.48, 0.465], s: [0.18, 0.14, 0.01], col: "#B59A45" }, // danger plate
  ],
  compressor: [
    { g: "box", p: [0, 0.06, 0], s: [1.0, 0.12, 0.6], col: "#3A3C40" },
    { g: "box", p: [-0.18, 0.34, 0], s: [0.42, 0.42, 0.42], col: "#4B5560" }, // pump block
    { g: "cyl", p: [0.24, 0.3, 0], s: [0.28, 0.36, 0.28], r: [0, 0, H], col: "#C9C4BC" }, // motor
    { g: "cyl", p: [-0.18, 0.62, 0], s: [0.3, 0.06, 0.3], col: "#2F3237" }, // filter
    { g: "cyl", p: [0.1, 0.62, -0.62], s: [0.42, 1.0, 0.42], col: "#5D626A" }, // air receiver
    { g: "cyl", p: [0.1, 1.14, -0.62], s: [0.32, 0.06, 0.32], col: "#4B4F55" },
    { g: "cyl", p: [0.1, 0.08, -0.62], s: [0.5, 0.16, 0.5], col: "#3A3C40" },
  ],
  intake: [
    ...[-0.32, 0.32].flatMap((x) =>
      [-0.32, 0.32].map((z) => ({
        g: "box" as const,
        p: [x, 0.35, z] as [number, number, number],
        s: [0.05, 0.7, 0.05] as [number, number, number],
        col: "#4B4F55",
      })),
    ),
    { g: "cone", p: [0, 0.95, 0], s: [0.85, 0.55, 0.85], col: "#6A6355" }, // hopper
    { g: "cyl", p: [0, 1.24, 0], s: [0.88, 0.04, 0.88], col: "#4B4F55" },
    { g: "box", p: [0.55, 0.16, 0.1], s: [0.32, 0.3, 0.42], col: "#D8CDB2" }, // grain sacks
    { g: "box", p: [0.55, 0.42, 0.1], s: [0.3, 0.22, 0.4], col: "#CFC3A6" },
  ],
  tank: [
    ...[-0.32, 0.32].flatMap((x) =>
      [-0.32, 0.32].map((z) => ({
        g: "box" as const,
        p: [x, 0.9, z] as [number, number, number],
        s: [0.06, 1.8, 0.06] as [number, number, number],
        col: "#4B4F55",
      })),
    ),
    { g: "box", p: [0, 1.82, 0], s: [0.8, 0.06, 0.8], col: "#3A3C40" }, // platform
    { g: "cyl", p: [0, 2.22, 0], s: [0.72, 0.74, 0.72], col: "#1E2023" }, // black plastic tank
    { g: "cyl", p: [0, 2.06, 0], s: [0.74, 0.04, 0.74], col: "#2A2C30" }, // ribs
    { g: "cyl", p: [0, 2.36, 0], s: [0.74, 0.04, 0.74], col: "#2A2C30" },
    { g: "cone", p: [0, 2.66, 0], s: [0.72, 0.14, 0.72], col: "#1E2023" },
    { g: "cyl", p: [0.3, 0.9, 0.3], s: [0.05, 1.8, 0.05], col: "#5D626A" }, // down pipe
  ],
  dispatch: [
    { g: "box", p: [0, 0.05, 0], s: [0.8, 0.1, 0.6], col: "#4A3B2A" }, // pallet
    { g: "box", p: [-0.2, 0.22, 0], s: [0.34, 0.24, 0.52], col: "#6B5A44" }, // goods
    { g: "box", p: [0.2, 0.22, 0], s: [0.34, 0.24, 0.52], col: "#5F503D" },
    { g: "box", p: [0, 0.44, 0], s: [0.34, 0.2, 0.5], col: "#6B5A44" },
  ],
};
/** The flour mill's dispatch is flour sacks, not crates. */
export const SACKS: UPart[] = [
  { g: "box", p: [0, 0.05, 0], s: [0.8, 0.1, 0.6], col: "#4A3B2A" },
  { g: "box", p: [-0.2, 0.2, 0], s: [0.34, 0.2, 0.52], col: "#E4D8BC" },
  { g: "box", p: [0.2, 0.2, 0], s: [0.34, 0.2, 0.52], col: "#DCCFB0" },
  { g: "box", p: [0, 0.39, 0], s: [0.34, 0.18, 0.5], col: "#E4D8BC" },
];
