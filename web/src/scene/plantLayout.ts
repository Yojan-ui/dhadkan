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
  standby: "#76726C",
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
type UPart = Omit<Part, "c"> & { col: string; surf?: [number, number] };
type V = [number, number, number];
const GREY = "#55524B",
  DARK = "#33312E",
  STEEL = "#8E8B84";
const corners = (x: number, z: number, y: number, s: V, col: string): UPart[] =>
  [-x, x].flatMap((px) => [-z, z].map((pz) => ({ g: "box" as const, p: [px, y, pz] as V, s, col })));
export const UTIL_PARTS: Record<string, UPart[]> = {
  transformer: [
    { g: "box", p: [0, 0.08, 0], s: [1.15, 0.16, 0.95], col: DARK }, // plinth
    { g: "rbox", p: [0, 0.5, 0], s: [0.5, 0.68, 0.42], col: "#56605A" }, // tank
    ...[-1, 1].flatMap((side) =>
      Array.from({ length: 7 }, (_, k): UPart => ({
        g: "box",
        p: [side * 0.32, 0.48, -0.165 + k * 0.055],
        s: [0.13, 0.54, 0.018],
        col: "#4A524D",
      })),
    ), // cooling radiators
    { g: "cyl", p: [0.02, 0.98, -0.16], s: [0.16, 0.5, 0.16], r: [0, 0, H], col: "#56605A" }, // oil conservator
    { g: "cyl", p: [-0.12, 0.88, -0.16], s: [0.035, 0.12, 0.035], col: "#4A524D", fine: true },
    ...[-0.16, 0, 0.16].flatMap((x): UPart[] => [
      { g: "cyl", p: [x, 0.95, 0.06], s: [0.05, 0.24, 0.05], col: "#B8B2A6" }, // bushings, with their skirts
      { g: "cyl", p: [x, 0.92, 0.06], s: [0.09, 0.018, 0.09], col: "#B8B2A6", fine: true },
      { g: "cyl", p: [x, 0.98, 0.06], s: [0.08, 0.018, 0.08], col: "#B8B2A6", fine: true },
      { g: "hex", p: [x, 1.085, 0.06], s: [0.035, 0.04, 0.035], col: "#B88A4A", surf: [0.3, 1], fine: true },
    ]),
    ...corners(0.55, 0.45, 0.42, [0.04, 0.68, 0.04], GREY), // fence posts
    { g: "box", p: [0, 0.72, 0.45], s: [1.1, 0.025, 0.02], col: GREY },
    { g: "box", p: [0, 0.32, 0.45], s: [1.1, 0.025, 0.02], col: GREY },
    { g: "box", p: [0, 0.72, -0.45], s: [1.1, 0.025, 0.02], col: GREY },
    ...Array.from({ length: 12 }, (_, k): UPart => ({
      g: "box",
      p: [-0.5 + (k * 1.0) / 11, 0.52, 0.45],
      s: [0.012, 0.4, 0.012],
      col: GREY,
      fine: true,
    })),
    { g: "box", p: [0.22, 0.5, 0.465], s: [0.18, 0.14, 0.01], col: "#B59A45" }, // danger plate
  ],
  compressor: [
    { g: "rbox", p: [0, 0.06, 0], s: [1.0, 0.12, 0.6], col: DARK },
    { g: "rbox", p: [-0.18, 0.28, 0], s: [0.34, 0.32, 0.36], col: "#5A574F" }, // crankcase
    ...[0, 1, 2, 3, 4].map((k): UPart => ({
      g: "cyl",
      p: [-0.18, 0.47 + k * 0.035, 0],
      s: [0.27, 0.014, 0.27],
      col: STEEL,
    })), // cylinder fins
    { g: "cyl", p: [-0.18, 0.54, 0], s: [0.2, 0.2, 0.2], col: "#5A574F" },
    { g: "drum", p: [-0.18, 0.66, 0], s: [0.24, 0.05, 0.24], col: DARK }, // head and filter
    { g: "drum", p: [-0.04, 0.62, 0.1], s: [0.12, 0.12, 0.12], col: "#B88A4A", surf: [0.4, 0.8], fine: true },
    { g: "fin", p: [0.27, 0.3, -0.03], s: [0.27, 0.34, 0.27], r: [H, 0, 0], col: "#74726C" }, // motor
    { g: "box", p: [0.27, 0.15, -0.03], s: [0.26, 0.06, 0.28], col: DARK },
    {
      g: "sheave",
      p: [-0.18, 0.3, 0.24],
      s: [0.42, 0.05, 0.42],
      r: [H, 0, 0],
      col: STEEL,
      surf: [0.4, 0.9],
      mo: { k: "spin", axis: "z", at: [-0.18, 0.3, 0.24], rate: 1 },
    }, // flywheel: the yard's air supply always runs
    {
      g: "sheave",
      p: [0.27, 0.3, 0.24],
      s: [0.14, 0.05, 0.14],
      r: [H, 0, 0],
      col: STEEL,
      surf: [0.4, 0.9],
      mo: { k: "spin", axis: "z", at: [0.27, 0.3, 0.24], rate: 3 },
    },
    { g: "box", p: [0.045, 0.4175, 0.24], s: [0.465, 0.014, 0.03], r: [0, 0, -0.254], col: "#1b1a19" }, // its belt
    { g: "box", p: [0.045, 0.1825, 0.24], s: [0.465, 0.014, 0.03], r: [0, 0, 0.254], col: "#1b1a19" },
    { g: "cyl", p: [0.1, 0.62, -0.62], s: [0.42, 0.84, 0.42], col: "#66625A" }, // air receiver
    { g: "dome", p: [0.1, 1.09, -0.62], s: [0.42, 0.14, 0.42], col: "#66625A" },
    { g: "cyl", p: [0.1, 0.42, -0.62], s: [0.432, 0.02, 0.432], col: GREY, fine: true },
    { g: "cyl", p: [0.1, 0.86, -0.62], s: [0.432, 0.02, 0.432], col: GREY, fine: true },
    { g: "cyl", p: [0.1, 0.1, -0.62], s: [0.46, 0.2, 0.46], col: DARK },
    {
      g: "cyl",
      p: [-0.18, 0.72, -0.3],
      s: [0.035, 0.62, 0.035],
      r: [H, 0, 0],
      col: "#B88A4A",
      surf: [0.35, 0.9],
    }, // delivery pipe
  ],
  intake: [
    ...corners(0.32, 0.32, 0.35, [0.05, 0.7, 0.05], GREY),
    { g: "cone", p: [0, 0.95, 0], s: [0.85, 0.55, 0.85], col: "#6A6355" }, // hopper
    { g: "cyl", p: [0, 1.24, 0], s: [0.88, 0.04, 0.88], col: GREY },
    { g: "dome", p: [0, 1.29, 0], s: [0.8, 0.1, 0.8], col: "#A97F43", surf: [0.9, 0] }, // grain
    { g: "cyl", p: [0, 0.55, 0], s: [0.16, 0.3, 0.16], col: "#6A6355" },
    { g: "sack", p: [0.55, 0.13, 0.1], s: [0.46, 0.2, 0.32], r: [0, H, 0], col: "#D8CDB2", surf: [0.9, 0] }, // grain sacks
    {
      g: "sack",
      p: [0.56, 0.31, 0.12],
      s: [0.46, 0.2, 0.32],
      r: [0, H - 0.12, 0],
      col: "#CFC3A6",
      surf: [0.9, 0],
    },
    {
      g: "sack",
      p: [0.54, 0.49, 0.08],
      s: [0.44, 0.19, 0.3],
      r: [0, H + 0.1, 0],
      col: "#D8CDB2",
      surf: [0.9, 0],
    },
  ],
  tank: [
    ...corners(0.32, 0.32, 0.9, [0.06, 1.8, 0.06], GREY),
    ...[0.55, 1.2].flatMap((y): UPart[] => [
      { g: "box", p: [0, y, 0.32], s: [0.64, 0.035, 0.03], col: GREY },
      { g: "box", p: [0, y, -0.32], s: [0.64, 0.035, 0.03], col: GREY },
      { g: "box", p: [0.32, y, 0], s: [0.03, 0.035, 0.64], col: GREY },
      { g: "box", p: [-0.32, y, 0], s: [0.03, 0.035, 0.64], col: GREY },
    ]), // braces
    { g: "box", p: [0, 1.82, 0], s: [0.8, 0.06, 0.8], col: DARK }, // platform
    { g: "cyl", p: [0, 2.2, 0], s: [0.7, 0.7, 0.7], col: "#1F1E1D" }, // black plastic tank
    ...[1.96, 2.12, 2.28, 2.44].map((y): UPart => ({
      g: "drum",
      p: [0, y, 0],
      s: [0.74, 0.07, 0.74],
      col: "#262523",
    })), // ribs
    { g: "dome", p: [0, 2.61, 0], s: [0.7, 0.14, 0.7], col: "#1F1E1D" },
    { g: "cyl", p: [0, 2.69, 0], s: [0.22, 0.05, 0.22], col: "#2C2A28" }, // lid
    { g: "cyl", p: [0.3, 0.9, 0.36], s: [0.05, 1.8, 0.05], col: "#6F8C7A" }, // down pipe and its valve
    {
      g: "hand",
      p: [0.3, 0.8, 0.43],
      s: [0.15, 0.03, 0.15],
      r: [H, 0, 0],
      col: "#B88A4A",
      surf: [0.35, 1],
      fine: true,
    },
    ...Array.from({ length: 9 }, (_, k): UPart => ({
      g: "box",
      p: [-0.1, 0.2 + k * 0.2, 0.37],
      s: [0.2, 0.016, 0.016],
      col: STEEL,
      fine: true,
    })), // ladder
    { g: "box", p: [-0.2, 0.95, 0.37], s: [0.018, 1.85, 0.018], col: STEEL, fine: true },
    { g: "box", p: [0, 0.95, 0.37], s: [0.018, 1.85, 0.018], col: STEEL, fine: true },
  ],
  dispatch: [
    ...pallet(),
    { g: "crate", p: [-0.2, 0.25, 0.13], s: [0.34, 0.26, 0.26], col: "#6B5A44", surf: [0.85, 0] }, // goods
    { g: "crate", p: [-0.2, 0.25, -0.15], s: [0.34, 0.26, 0.26], col: "#64533E", surf: [0.85, 0] },
    { g: "crate", p: [0.19, 0.25, 0.13], s: [0.34, 0.26, 0.26], col: "#5F503D", surf: [0.85, 0] },
    { g: "crate", p: [0.19, 0.25, -0.15], s: [0.34, 0.26, 0.26], col: "#6B5A44", surf: [0.85, 0] },
    {
      g: "crate",
      p: [0.02, 0.51, 0],
      s: [0.34, 0.24, 0.28],
      r: [0, 0.2, 0],
      col: "#6B5A44",
      surf: [0.85, 0],
    },
  ],
};
/** A wooden pallet: three runners and five boards. */
function pallet(): UPart[] {
  return [
    ...[-0.34, 0, 0.34].map((x): UPart => ({
      g: "box",
      p: [x, 0.04, 0],
      s: [0.08, 0.08, 0.6],
      col: "#4A3B2A",
      surf: [0.9, 0],
    })),
    ...[-0.25, -0.125, 0, 0.125, 0.25].map((z): UPart => ({
      g: "box",
      p: [0, 0.095, z],
      s: [0.8, 0.025, 0.09],
      col: "#5A4833",
      surf: [0.9, 0],
    })),
  ];
}
/** The flour mill's dispatch is flour sacks, not crates. */
export const SACKS: UPart[] = [
  ...pallet(),
  ...[-0.2, 0.2].flatMap((x) =>
    [-0.14, 0.14].map((z, k): UPart => ({
      g: "sack",
      p: [x, 0.2, z],
      s: [0.4, 0.19, 0.28],
      col: k ? "#E4D8BC" : "#DCCFB0",
      surf: [0.9, 0],
    })),
  ),
  { g: "sack", p: [-0.06, 0.37, 0], s: [0.3, 0.18, 0.5], r: [0, 0.1, 0], col: "#E4D8BC", surf: [0.9, 0] },
];
