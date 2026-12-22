// A small industrial estate: the sheds stand in a row on one ground plane, facing a shared road.
// The map is schematic (not to scale); travel times come from the real km in sim/cluster.json.
import * as THREE from "three";
import type { Factory, Machine, Shape } from "../api";
import type { Motion } from "./rig";
import { SLOTS } from "./slots";

export const SHED = { w: 5.6, d: 4.6, wall: 0.45, roof: 2.5 };
const GAP = 1.6;
export const ROAD = { z: SHED.d / 2 + 1.45, w: 2.0 };

export function shedCenter(i: number, n: number) {
  return new THREE.Vector3((i - (n - 1) / 2) * (SHED.w + GAP), 0, 0);
}
export const roadPoint = (x: number, lane = 0) => new THREE.Vector3(x, 0.05, ROAD.z + lane);
export function basePoint(n: number) {
  return roadPoint(-((n - 1) / 2) * (SHED.w + GAP) - SHED.w / 2 - 0.9);
}
export function estateExtent(n: number) {
  const half = ((n - 1) / 2) * (SHED.w + GAP) + SHED.w / 2;
  return { minX: -half - 1.4, maxX: half + 0.6, minZ: -SHED.d / 2 - 0.3, maxZ: ROAD.z + ROAD.w / 2 + 0.2 };
}

export function machinePositions(factories: Factory[], machines: Machine[]) {
  const pos: Record<string, THREE.Vector3> = {};
  factories.forEach((f, fi) => {
    const c = shedCenter(fi, factories.length);
    machines
      .filter((m) => m.factory === f.id)
      .forEach((m, i) => {
        const [x, z] = SLOTS[i % SLOTS.length];
        pos[m.id] = new THREE.Vector3(c.x + x, 0.12, c.z + z);
      });
  });
  return pos;
}

export type Geo =
  | "box"
  | "rbox"
  | "cyl"
  | "cone"
  | "fin"
  | "drum"
  | "hex"
  | "dome"
  | "elbow"
  | "sheave"
  | "fan"
  | "impeller"
  | "cage"
  | "casing"
  | "gear22"
  | "gear20"
  | "coupling"
  | "guard"
  | "hand"
  | "stone"
  | "yarns"
  | "heddle"
  | "ibeam"
  | "sheet"
  | "sack"
  | "crate";
export type Paint =
  "body" | "accent" | "iron" | "steel" | "cream" | "dark" | "rubber" | "brass" | "grain" | "stone" | "paint";
export interface Part {
  g: Geo;
  p: [number, number, number];
  s: [number, number, number];
  r?: [number, number, number];
  c: Paint;
  /** what it does while the machine runs (scene/rig.ts); its rate follows the machine's ASSUMED speed */
  mo?: Motion;
  /** small detail: phones leave it out, and the alert outline ignores it */
  fine?: true;
}
/** A pulley, gear, fan or wheel that turns: a unit piece with its axis along y, turned onto `axis`. `ratio` = its
 * speed relative to the motor's, in hundredths. */
export interface Spinner {
  g: Geo;
  p: [number, number, number];
  axis: "x" | "y" | "z";
  radius: number;
  width: number;
  ratio: number;
  c: Paint;
  ph?: number;
}
/** A belt between two spinners of the same shape (indices into its spinner list). */
export type Belt = [number, number];

export const ACCENT: Record<Shape, string> = {
  pump: "#2C5A41", // pump-house green enamel
  motor: "#6B675C", // blower: warm machinery grey
  loom: "#4E5A4C", // loom: dark sage frame
  mill: "#D8CCAE", // mill cream
};
export { PAINTS as PAINT } from "./geo";

const H = Math.PI / 2;
type V = [number, number, number];
/** Turns a unit piece's axis (y) onto x, y or z. */
const ONTO: Record<"x" | "y" | "z", V> = { x: [0, 0, -H], y: [0, 0, 0], z: [H, 0, 0] };
/** Four anchor bolts at the corners of a base plate (decoration, appended after the named parts). */
const bolts = (hx: number, hz: number, y: number, cx = 0): Part[] =>
  [-1, 1].flatMap((sx) =>
    [-1, 1].map((sz) => ({
      g: "hex" as const,
      p: [cx + sx * hx, y, sz * hz] as V,
      s: [0.04, 0.035, 0.04] as V,
      c: "steel" as const,
      fine: true as const,
    })),
  );
/** Bolt heads round a flange or a cover: n of them on radius R about `axis`. */
const ring = (c: V, axis: "x" | "y" | "z", R: number, n: number, d = 0.026, len = 0.05): Part[] =>
  Array.from({ length: n }, (_, k) => {
    const a = ((k + 0.5) / n) * Math.PI * 2;
    const u = Math.cos(a) * R,
      v = Math.sin(a) * R;
    const p: V =
      axis === "x"
        ? [c[0], c[1] + u, c[2] + v]
        : axis === "y"
          ? [c[0] + u, c[1], c[2] + v]
          : [c[0] + u, c[1] + v, c[2]];
    return { g: "hex", p, s: [d, len, d], r: ONTO[axis], c: "steel", fine: true };
  });
/** A gravity louvre: flaps hinged along x that the airflow holds open; they hang shut when the fan stops. */
const louvre = (x: number, z: number, ys: number[], w: number, h: number): Part[] =>
  ys.map((y) => ({
    g: "box",
    p: [x, y - h / 2, z],
    s: [w, h, 0.01],
    c: "body",
    mo: { k: "vane", axis: "x", at: [x, y, z], amp: -0.95 },
  }));

/** A turning piece as an ordinary part (what the floor and the close-up draw). */
export function spinPart(s: Spinner): Part {
  return {
    g: s.g,
    p: s.p,
    s: [s.radius * 2, s.width, s.radius * 2],
    r: ONTO[s.axis],
    c: s.c,
    mo: { k: "spin", axis: s.axis, at: s.p, rate: s.ratio, ph: s.ph },
  };
}

// The loom's warp: two sheets of yarn run from the back rest, through their heddle frames, to the cloth's edge.
// The frames rise and fall in turn, so each sheet hinges at its two fixed ends and the shed opens between them.
const WARP = { y: 0.76, back: -0.36, front: 0.22, lift: 0.045 };
const warp = (zh: number, ph: number, dx: number): Part[] => {
  const rear = zh - WARP.back,
    fore = WARP.front - zh;
  return [
    {
      g: "yarns",
      p: [dx, WARP.y, (WARP.back + zh) / 2],
      s: [1.14, 0.006, rear],
      c: "cream",
      mo: { k: "swing", axis: "x", at: [0, WARP.y, WARP.back], amp: -Math.asin(WARP.lift / rear), ph },
    },
    {
      g: "yarns",
      p: [dx, WARP.y, (zh + WARP.front) / 2],
      s: [1.14, 0.006, fore],
      c: "cream",
      mo: { k: "swing", axis: "x", at: [0, WARP.y, WARP.front], amp: Math.asin(WARP.lift / fore), ph },
    },
  ];
};

// Each shape fits in about 2.2 x 1.0 m, origin on the floor at its centre. Named parts come first, in the
// order machine/anatomy.ts indexes them; detail (bolts, nameplates, conduit, pipework) is appended after.
export const SHAPES: Record<Shape, { parts: Part[]; spin: Spinner[]; belts: Belt[] }> = {
  pump: {
    parts: [
      { g: "rbox", p: [0, 0.06, 0], s: [1.45, 0.12, 0.62], c: "iron" },
      { g: "rbox", p: [-0.32, 0.15, 0], s: [0.5, 0.08, 0.42], c: "iron" },
      { g: "fin", p: [-0.32, 0.36, 0], s: [0.44, 0.62, 0.44], r: [0, 0, H], c: "body" }, // motor, finned frame
      { g: "drum", p: [-0.64, 0.36, 0], s: [0.42, 0.06, 0.42], r: [0, 0, H], c: "dark" }, // NDE end shield
      { g: "drum", p: [-0.0, 0.36, 0], s: [0.42, 0.06, 0.42], r: [0, 0, H], c: "dark" }, // DE end shield
      { g: "drum", p: [-0.7, 0.36, 0], s: [0.4, 0.08, 0.4], r: [0, 0, H], c: "iron" }, // fan cowl
      { g: "rbox", p: [-0.3, 0.62, 0], s: [0.16, 0.1, 0.14], c: "body" }, // terminal box
      { g: "casing", p: [0.36, 0.38, 0], s: [0.62, 0.3, 0.62], r: [H, 0, 0], c: "accent" }, // volute, cut open
      { g: "rbox", p: [0.36, 0.14, 0], s: [0.3, 0.12, 0.34], c: "iron" },
      { g: "cyl", p: [0.86, 0.38, 0], s: [0.17, 0.7, 0.17], r: [0, 0, H], c: "accent" }, // inlet pipe
      { g: "cyl", p: [0.69, 0.38, 0], s: [0.27, 0.04, 0.27], r: [0, 0, H], c: "iron" },
      { g: "cyl", p: [1.19, 0.38, 0], s: [0.27, 0.04, 0.27], r: [0, 0, H], c: "iron" },
      { g: "cyl", p: [0.36, 0.84, 0], s: [0.15, 0.44, 0.15], c: "accent" }, // outlet pipe
      { g: "cyl", p: [0.36, 0.71, 0], s: [0.25, 0.04, 0.25], c: "iron" },
      { g: "cyl", p: [0.36, 1.05, 0], s: [0.25, 0.04, 0.25], c: "iron" },
      { g: "cyl", p: [0.36, 0.9, 0.105], s: [0.09, 0.02, 0.09], r: [H, 0, 0], c: "cream" }, // gauge face
      // detail
      ...bolts(0.66, 0.25, 0.135),
      { g: "cyl", p: [0.36, 0.9, 0.088], s: [0.11, 0.025, 0.11], r: [H, 0, 0], c: "brass" }, // gauge bezel
      { g: "cyl", p: [0.36, 0.9, 0.07], s: [0.02, 0.04, 0.02], r: [H, 0, 0], c: "brass", fine: true }, // stem
      { g: "elbow", p: [0.36, 1.07, -0.1125], s: [0.15, 0.15, 0.15], r: [0, -H, 0], c: "accent" }, // outlet bend
      { g: "cyl", p: [0.36, 1.1825, -0.42], s: [0.15, 0.62, 0.15], r: [H, 0, 0], c: "accent" }, // to the header
      { g: "cyl", p: [0.36, 1.1825, -0.2], s: [0.25, 0.04, 0.25], r: [H, 0, 0], c: "iron" },
      { g: "box", p: [-0.32, 0.4, 0.222], s: [0.13, 0.07, 0.006], c: "steel", fine: true }, // nameplate
      { g: "cyl", p: [-0.3, 0.37, -0.26], s: [0.035, 0.5, 0.035], c: "rubber" }, // cable conduit
      { g: "cyl", p: [-0.3, 0.62, -0.16], s: [0.035, 0.2, 0.035], r: [H, 0, 0], c: "rubber" },
      { g: "cyl", p: [0.36, 0.38, -0.17], s: [0.12, 0.06, 0.12], r: [H, 0, 0], c: "dark" }, // bearing housing
      { g: "guard", p: [-0.8, 0.36, 0], s: [0.4, 0.03, 0.4], r: [0, 0, H], c: "steel" }, // fan guard
      { g: "cyl", p: [0.145, 0.36, 0], s: [0.05, 0.2, 0.05], r: [0, 0, H], c: "steel" }, // pump shaft
      { g: "rbox", p: [-0.52, 0.17, 0.2], s: [0.12, 0.08, 0.12], c: "body", fine: true }, // motor feet
      { g: "rbox", p: [-0.12, 0.17, 0.2], s: [0.12, 0.08, 0.12], c: "body", fine: true },
      { g: "hex", p: [-0.64, 0.585, 0], s: [0.024, 0.05, 0.024], c: "brass", fine: true }, // grease nipples
      { g: "hex", p: [0, 0.585, 0], s: [0.024, 0.05, 0.024], c: "brass", fine: true },
      { g: "drum", p: [0.36, 1.1825, -0.46], s: [0.21, 0.16, 0.21], r: [H, 0, 0], c: "iron" }, // gate valve
      { g: "cyl", p: [0.36, 1.33, -0.46], s: [0.03, 0.16, 0.03], c: "steel", fine: true },
      { g: "hand", p: [0.36, 1.41, -0.46], s: [0.22, 0.05, 0.22], c: "brass" }, // its handwheel
      { g: "cyl", p: [1.08, 0.2, 0], s: [0.05, 0.24, 0.05], c: "iron", fine: true }, // inlet pipe stand
      { g: "rbox", p: [1.08, 0.075, 0], s: [0.16, 0.03, 0.16], c: "iron", fine: true },
      ...ring([0.36, 0.38, 0.165], "z", 0.231, 10),
      ...ring([1.19, 0.38, 0], "x", 0.108, 6),
      ...ring([0.36, 1.05, 0], "y", 0.1, 6),
    ],
    spin: [
      { g: "coupling", p: [0.075, 0.36, 0], axis: "x", radius: 0.12, width: 0.075, ratio: 1, c: "steel" },
      { g: "fan", p: [-0.765, 0.36, 0], axis: "x", radius: 0.175, width: 0.07, ratio: 1, c: "dark" }, // motor fan
      { g: "impeller", p: [0.36, 0.38, 0.035], axis: "z", radius: 0.2, width: 0.13, ratio: 1, c: "brass" },
    ],
    belts: [],
  },
  motor: {
    parts: [
      { g: "rbox", p: [0, 0.06, 0], s: [1.4, 0.12, 0.72], c: "iron" },
      { g: "rbox", p: [-0.38, 0.14, -0.02], s: [0.42, 0.08, 0.46], c: "iron" },
      { g: "fin", p: [-0.38, 0.32, -0.02], s: [0.4, 0.5, 0.4], r: [H, 0, 0], c: "body" }, // motor
      { g: "drum", p: [-0.38, 0.32, -0.28], s: [0.38, 0.06, 0.38], r: [H, 0, 0], c: "dark" },
      { g: "drum", p: [-0.38, 0.32, 0.23], s: [0.38, 0.06, 0.38], r: [H, 0, 0], c: "dark" },
      { g: "rbox", p: [-0.38, 0.56, 0], s: [0.14, 0.1, 0.16], c: "body" },
      { g: "cyl", p: [-0.38, 0.32, 0.3], s: [0.045, 0.12, 0.045], r: [H, 0, 0], c: "steel" }, // shaft
      { g: "rbox", p: [0.3, 0.28, -0.05], s: [0.5, 0.32, 0.34], c: "iron" }, // pedestal
      { g: "casing", p: [0.3, 0.7, -0.05], s: [0.92, 0.34, 0.92], r: [H, 0, 0], c: "accent" }, // blower housing
      { g: "cyl", p: [0.3, 0.7, -0.24], s: [0.38, 0.06, 0.38], r: [H, 0, 0], c: "iron" }, // inlet ring
      { g: "rbox", p: [0.3, 1.2, -0.05], s: [0.32, 0.3, 0.3], c: "accent" }, // outlet duct
      { g: "rbox", p: [0.3, 1.37, -0.05], s: [0.4, 0.05, 0.38], c: "iron" },
      { g: "cyl", p: [0.3, 0.7, 0.2], s: [0.045, 0.26, 0.045], r: [H, 0, 0], c: "steel" },
      // detail
      ...bolts(0.64, 0.3, 0.135),
      { g: "drum", p: [-0.38, 0.32, -0.34], s: [0.36, 0.08, 0.36], r: [H, 0, 0], c: "iron" }, // fan cowl
      { g: "box", p: [-0.177, 0.34, 0.0], s: [0.006, 0.07, 0.12], c: "steel", fine: true }, // nameplate (side)
      { g: "drum", p: [0.3, 0.7, 0.15], s: [0.15, 0.09, 0.15], r: [H, 0, 0], c: "dark" }, // bearing housing
      { g: "rbox", p: [0.3, 1.66, -0.05], s: [0.3, 0.52, 0.28], c: "accent" }, // duct, louvred at the front
      { g: "cyl", p: [-0.38, 0.38, -0.52], s: [0.035, 0.5, 0.035], c: "rubber" }, // cable conduit
      ...[0, 1, 2].map((k): Part => ({
        g: "box",
        p: [0.3, 0.7, 0.13],
        s: [0.68, 0.035, 0.025],
        r: [0, 0, (k * Math.PI) / 3 + H / 3],
        c: "iron",
      })), // spider that carries the bearing
      { g: "box", p: [0.3, 1.66, 0.092], s: [0.25, 0.42, 0.012], c: "rubber" }, // louvre opening
      ...louvre(0.3, 0.104, [1.85, 1.75, 1.65, 1.55], 0.24, 0.095),
      { g: "rbox", p: [0.3, 1.92, -0.05], s: [0.36, 0.03, 0.34], c: "iron" }, // duct cap
      { g: "guard", p: [-0.38, 0.32, -0.44], s: [0.36, 0.03, 0.36], r: [H, 0, 0], c: "steel" },
      { g: "hex", p: [0.3, 0.79, 0.15], s: [0.022, 0.05, 0.022], c: "brass", fine: true }, // grease nipples
      { g: "hex", p: [-0.38, 0.525, 0.23], s: [0.022, 0.05, 0.022], c: "brass", fine: true },
      { g: "rbox", p: [-0.53, 0.15, 0.14], s: [0.1, 0.07, 0.12], c: "body", fine: true }, // motor feet
      { g: "rbox", p: [-0.23, 0.15, 0.14], s: [0.1, 0.07, 0.12], c: "body", fine: true },
      ...ring([0.3, 0.7, 0.145], "z", 0.343, 12),
    ],
    spin: [
      { g: "sheave", p: [-0.38, 0.32, 0.34], axis: "z", radius: 0.09, width: 0.07, ratio: 1, c: "steel" },
      { g: "sheave", p: [0.3, 0.7, 0.34], axis: "z", radius: 0.18, width: 0.07, ratio: 0.5, c: "steel" },
      { g: "cage", p: [0.3, 0.7, -0.02], axis: "z", radius: 0.29, width: 0.2, ratio: 0.5, c: "steel" }, // blower wheel
      { g: "fan", p: [-0.38, 0.32, -0.4], axis: "z", radius: 0.16, width: 0.07, ratio: 1, c: "dark" }, // motor fan
    ],
    belts: [[0, 1]],
  },
  loom: {
    parts: [
      { g: "rbox", p: [-0.66, 0.48, 0], s: [0.08, 0.92, 0.86], c: "accent" }, // side frames
      { g: "rbox", p: [0.66, 0.48, 0], s: [0.08, 0.92, 0.86], c: "accent" },
      { g: "rbox", p: [0, 0.04, -0.38], s: [1.4, 0.08, 0.08], c: "iron" },
      { g: "rbox", p: [0, 0.04, 0.38], s: [1.4, 0.08, 0.08], c: "iron" },
      { g: "rbox", p: [0, 0.98, -0.42], s: [1.42, 0.07, 0.07], c: "accent" }, // top beam
      { g: "cyl", p: [0, 0.34, -0.26], s: [0.3, 1.16, 0.3], r: [0, 0, H], c: "cream" }, // warp beam, wound with yarn
      { g: "box", p: [0, 0.58, -0.34], s: [1.14, 0.38, 0.008], r: [0.1, 0, 0], c: "cream" }, // yarn up to the back rest
      {
        g: "rbox",
        p: [0, 0.78, 0.13],
        s: [1.2, 0.17, 0.03],
        c: "steel",
        mo: { k: "slide", axis: "z", amp: 0.045 },
      }, // reed (beats up)
      { g: "rbox", p: [0, 0.74, 0.36], s: [1.3, 0.06, 0.08], c: "body" }, // breast beam
      { g: "cyl", p: [0, 0.42, 0.32], s: [0.2, 1.22, 0.2], r: [0, 0, H], c: "steel" }, // cloth roller
      { g: "cyl", p: [0, 0.42, 0.32], s: [0.25, 1.0, 0.25], r: [0, 0, H], c: "cream" }, // cloth
      { g: "cyl", p: [0, 0.36, 0.06], s: [0.05, 1.38, 0.05], r: [0, 0, H], c: "steel" }, // crank shaft
      { g: "fin", p: [-1.0, 0.2, 0.36], s: [0.28, 0.38, 0.28], r: [0, 0, H], c: "body" }, // drive motor
      { g: "rbox", p: [-1.0, 0.06, 0.36], s: [0.34, 0.1, 0.3], c: "iron" },
      // moving parts, appended so machine/anatomy.ts indices stay put: shuttle across the shed, two heddle frames
      {
        g: "rbox",
        p: [0, 0.755, 0.075],
        s: [0.17, 0.04, 0.05],
        c: "brass",
        mo: { k: "slide", axis: "x", amp: 0.5, rate: 0.5 },
      },
      {
        g: "heddle",
        p: [0, 0.79, -0.05],
        s: [1.18, 0.26, 0.02],
        c: "steel",
        mo: { k: "slide", axis: "y", amp: WARP.lift },
      },
      {
        g: "heddle",
        p: [0, 0.79, -0.12],
        s: [1.18, 0.26, 0.02],
        c: "steel",
        mo: { k: "slide", axis: "y", amp: WARP.lift, ph: Math.PI },
      },
      ...warp(-0.05, 0, 0),
      ...warp(-0.12, Math.PI, 1.14 / 28),
      { g: "box", p: [0, 0.768, 0.29], s: [1.14, 0.008, 0.15], c: "cream" }, // new cloth over the breast beam
      { g: "box", p: [0, 0.6, 0.405], s: [1.0, 0.3, 0.008], r: [0.17, 0, 0], c: "cream" }, // cloth down to its roller
      { g: "cyl", p: [0, 0.745, -0.37], s: [0.04, 1.26, 0.04], r: [0, 0, H], c: "steel" }, // back rest
      // the arms that beat the reed up, and the sticks that throw the shuttle
      ...[-0.52, 0.52].map((x): Part => ({
        g: "rbox",
        p: [x, 0.52, 0.13],
        s: [0.045, 0.4, 0.045],
        c: "iron",
        mo: { k: "swing", axis: "x", at: [x, 0.36, 0.13], amp: 0.107 },
      })),
      ...[-0.6, 0.6].map((x): Part => ({
        g: "rbox",
        p: [x, 0.6, 0.2],
        s: [0.03, 0.42, 0.035],
        c: "brass",
        mo: { k: "swing", axis: "z", at: [x, 0.4, 0.2], amp: 0.14, rate: 0.5, ph: H },
      })),
      // detail
      ...bolts(0.66, 0.38, 0.09),
      { g: "drum", p: [-1.2, 0.2, 0.36], s: [0.27, 0.05, 0.27], r: [0, 0, H], c: "dark" }, // motor end shields
      { g: "drum", p: [-0.8, 0.2, 0.36], s: [0.27, 0.05, 0.27], r: [0, 0, H], c: "dark" },
      { g: "cyl", p: [-0.66, 0.36, 0.06], s: [0.1, 0.1, 0.1], r: [0, 0, H], c: "dark" }, // crank bearings
      { g: "cyl", p: [0.66, 0.36, 0.06], s: [0.1, 0.1, 0.1], r: [0, 0, H], c: "dark" },
      { g: "rbox", p: [0, 0.99, -0.085], s: [1.32, 0.03, 0.14], c: "iron" }, // heddle top bar
      { g: "cyl", p: [-0.59, 0.34, -0.26], s: [0.4, 0.02, 0.4], r: [0, 0, H], c: "iron" }, // warp beam flanges
      { g: "cyl", p: [0.59, 0.34, -0.26], s: [0.4, 0.02, 0.4], r: [0, 0, H], c: "iron" },
      { g: "guard", p: [-1.27, 0.2, 0.36], s: [0.26, 0.025, 0.26], r: [0, 0, H], c: "steel" },
      { g: "cyl", p: [0.71, 0.42, 0.32], s: [0.05, 0.08, 0.05], r: [0, 0, H], c: "steel", fine: true }, // gear stub
      { g: "box", p: [0, 0.98, -0.383], s: [0.2, 0.045, 0.006], c: "steel", fine: true }, // maker's plate
    ],
    spin: [
      { g: "sheave", p: [-0.77, 0.2, 0.36], axis: "x", radius: 0.07, width: 0.06, ratio: 1, c: "steel" },
      { g: "sheave", p: [-0.77, 0.36, 0.06], axis: "x", radius: 0.233, width: 0.06, ratio: 0.3, c: "steel" }, // flywheel
      { g: "gear22", p: [0.735, 0.36, 0.06], axis: "x", radius: 0.14, width: 0.035, ratio: 0.3, c: "steel" }, // crank gear
      { g: "fan", p: [-1.245, 0.2, 0.36], axis: "x", radius: 0.12, width: 0.06, ratio: 1, c: "dark" }, // motor fan
      // meshes with the crank gear: 22 teeth drive 20, so it turns 1.1x as fast, the other way
      {
        g: "gear20",
        p: [0.735, 0.42, 0.32],
        axis: "x",
        radius: 0.1273,
        width: 0.035,
        ratio: -0.33,
        c: "brass",
        ph: Math.PI / 20,
      },
    ],
    belts: [[0, 1]],
  },
  mill: {
    parts: [
      { g: "rbox", p: [0, 0.26, 0], s: [0.72, 0.52, 0.72], c: "iron" }, // stand
      { g: "drum", p: [0, 0.66, 0], s: [0.86, 0.28, 0.86], c: "accent" }, // stone casing
      { g: "drum", p: [0, 0.81, 0], s: [0.78, 0.05, 0.78], c: "accent" },
      { g: "cone", p: [0, 1.1, 0], s: [0.6, 0.38, 0.6], c: "steel" }, // hopper (galvanised)
      { g: "cyl", p: [0, 1.3, 0], s: [0.62, 0.03, 0.62], c: "iron" },
      { g: "rbox", p: [0, 0.5, 0.42], s: [0.16, 0.1, 0.18], r: [-0.3, 0, 0], c: "iron" }, // spout
      {
        g: "sack",
        p: [0, 0.2, 0.56],
        s: [0.36, 0.28, 0.24],
        r: [0, 0, H],
        c: "cream",
        mo: { k: "slide", axis: "y", amp: 0.005, rate: 3 },
      }, // flour bag (filling)
      { g: "fin", p: [0.82, 0.2, -0.05], s: [0.3, 0.42, 0.3], r: [0, 0, H], c: "body" }, // motor
      { g: "rbox", p: [0.82, 0.06, -0.05], s: [0.4, 0.1, 0.34], c: "iron" },
      // detail
      ...bolts(0.3, 0.3, 0.02),
      { g: "drum", p: [1.03, 0.2, -0.05], s: [0.29, 0.05, 0.29], r: [0, 0, H], c: "dark" }, // motor end shields
      { g: "drum", p: [0.6, 0.2, -0.05], s: [0.29, 0.05, 0.29], r: [0, 0, H], c: "dark" },
      { g: "cyl", p: [0.44, 0.44, -0.05], s: [0.05, 0.2, 0.05], r: [0, 0, H], c: "steel" }, // stone shaft
      { g: "box", p: [0, 0.4, 0.365], s: [0.16, 0.08, 0.006], c: "steel", fine: true }, // nameplate
      { g: "hand", p: [0.2, 0.64, 0.43], s: [0.16, 0.04, 0.16], r: [H, 0, 0], c: "brass" }, // feed wheel
      { g: "dome", p: [0, 1.33, 0], s: [0.54, 0.09, 0.54], c: "grain" }, // grain in the hopper
      ...[0, 1, 2].map((k): Part => {
        const a = (k / 3) * Math.PI * 2 + 0.5;
        return {
          g: "cyl",
          p: [Math.cos(a) * 0.36, 1.06, Math.sin(a) * 0.36],
          s: [0.028, 0.5, 0.028],
          c: "iron",
        };
      }), // hopper legs
      { g: "cyl", p: [0, 1.24, 0], s: [0.74, 0.025, 0.74], c: "iron" }, // hopper ring
      {
        g: "rbox",
        p: [0, 0.93, 0.12],
        s: [0.1, 0.03, 0.24],
        c: "brass",
        mo: { k: "swing", axis: "x", at: [0, 0.93, 0], amp: 0.08, rate: 2 },
      }, // feed shoe, shaken by the stone
      { g: "cyl", p: [0, 0.42, 0.535], s: [0.055, 0.12, 0.055], c: "cream", mo: { k: "flow" } }, // flour
      { g: "guard", p: [1.1, 0.2, -0.05], s: [0.28, 0.025, 0.28], r: [0, 0, H], c: "steel" },
      ...ring([0, 0.815, 0], "y", 0.41, 10),
    ],
    spin: [
      { g: "sheave", p: [0.48, 0.2, -0.05], axis: "x", radius: 0.07, width: 0.07, ratio: 1, c: "steel" },
      { g: "sheave", p: [0.48, 0.44, -0.05], axis: "x", radius: 0.14, width: 0.07, ratio: 0.5, c: "steel" },
      { g: "fan", p: [1.075, 0.2, -0.05], axis: "x", radius: 0.13, width: 0.06, ratio: 1, c: "dark" }, // motor fan
      { g: "stone", p: [0, 0.865, 0], axis: "y", radius: 0.36, width: 0.08, ratio: 0.35, c: "stone" }, // runner stone
    ],
    belts: [[0, 1]],
  },
};

/** Height above the floor for ripples, rings' lights and floating labels. */
export const TOP: Record<Shape, number> = { pump: 1.1, motor: 1.4, loom: 1.04, mill: 1.32 };

const _q = new THREE.Quaternion();
const _e = new THREE.Euler();
/** A piece at rest, in the world. */
export function partMatrix(
  base: THREE.Vector3,
  part: Pick<Part, "p" | "s" | "r">,
  out = new THREE.Matrix4(),
) {
  _q.setFromEuler(_e.set(...(part.r ?? [0, 0, 0])));
  return out.compose(
    new THREE.Vector3(base.x + part.p[0], base.y + part.p[1], base.z + part.p[2]),
    _q,
    new THREE.Vector3(...part.s),
  );
}

const AXIS = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 1, 0), z: new THREE.Vector3(0, 0, 1) };

/** Printed marks along a belt, m apart: its travel is counted in these. */
export const MARK = 0.14;
const SPAN = 16,
  WRAP_SEG = 14;
/**
 * A belt as one closed loop round two pulleys: down one straight run, round a pulley, back along the other and
 * round the second, bedded in their grooves. Attributes: aLoop = (distance along the belt in marks, how freely
 * this point can flutter: 0 on a pulley, 1 at the middle of the slack run) and aOut = which way it flutters.
 */
export function beltLoop(a: Spinner, b: Spinner): THREE.BufferGeometry {
  const axis = AXIS[a.axis];
  const ca = new THREE.Vector3(...a.p),
    cb = new THREE.Vector3(...b.p);
  const ra = a.radius * 0.84,
    rb = b.radius * 0.84;
  const d = ca.distanceTo(cb);
  const u = cb.clone().sub(ca).normalize();
  const v = new THREE.Vector3().crossVectors(axis, u).normalize();
  const tilt = Math.asin((ra - rb) / d); // the straight runs lean when the pulleys differ in size
  const pts: { p: THREE.Vector3; n: THREE.Vector3; free: number }[] = [];
  const dir = (t: number) => u.clone().multiplyScalar(Math.cos(t)).addScaledVector(v, Math.sin(t));
  const up = Math.PI / 2 - tilt; // where the top run leaves both pulleys, measured from u
  const run = (from: THREE.Vector3, to: THREE.Vector3, n: THREE.Vector3, slack: number) => {
    for (let i = 0; i < SPAN; i++) {
      const t = i / SPAN;
      pts.push({ p: from.clone().lerp(to, t), n, free: slack * Math.sin(Math.PI * t) });
    }
  };
  const wrap = (c: THREE.Vector3, r: number, t0: number, t1: number) => {
    for (let i = 0; i < WRAP_SEG; i++) {
      const n = dir(t0 + ((t1 - t0) * i) / WRAP_SEG);
      pts.push({ p: c.clone().addScaledVector(n, r), n, free: 0 });
    }
  };
  const nTop = dir(up),
    nBot = dir(-up);
  run(ca.clone().addScaledVector(nTop, ra), cb.clone().addScaledVector(nTop, rb), nTop, 1);
  wrap(cb, rb, up, -up);
  run(cb.clone().addScaledVector(nBot, rb), ca.clone().addScaledVector(nBot, ra), nBot, 0.45);
  wrap(ca, ra, -up, up - Math.PI * 2);
  const lens = [0];
  for (let i = 1; i <= pts.length; i++)
    lens.push(lens[i - 1] + pts[i % pts.length].p.distanceTo(pts[i - 1].p));
  const marks = Math.round(lens[pts.length] / MARK); // a whole number, so the loop closes without a seam
  const w = (a.width * 0.62) / 2,
    h = 0.011;
  const pos: number[] = [],
    nor: number[] = [],
    loop: number[] = [],
    out: number[] = [],
    idx: number[] = [];
  // the section's four faces: outside, inside, and the two flanks
  const faces: [[number, number], [number, number], [number, number]][] = [
    [[-1, 1], [1, 1], [0, 1]],
    [[0.8, -1], [-0.8, -1], [0, -1]],
    [[1, 1], [0.8, -1], [1, 0]],
    [[-0.8, -1], [-1, 1], [-1, 0]],
  ]; // prettier-ignore
  for (const [e0, e1, fn] of faces) {
    const base = pos.length / 3;
    for (let i = 0; i <= pts.length; i++) {
      const q = pts[i % pts.length];
      for (const [x, y] of [e0, e1]) {
        const p = q.p
          .clone()
          .addScaledVector(axis, x * w)
          .addScaledVector(q.n, y * h);
        pos.push(p.x, p.y, p.z);
        const n = axis.clone().multiplyScalar(fn[0]).addScaledVector(q.n, fn[1]);
        nor.push(n.x, n.y, n.z);
        loop.push((lens[i] / lens[pts.length]) * marks, q.free);
        out.push(q.n.x, q.n.y, q.n.z);
      }
    }
    for (let i = 0; i < pts.length; i++) {
      const k = base + i * 2;
      idx.push(k, k + 2, k + 1, k + 1, k + 2, k + 3);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute("aLoop", new THREE.Float32BufferAttribute(loop, 2));
  g.setAttribute("aOut", new THREE.Float32BufferAttribute(out, 3));
  g.setIndex(idx);
  return g;
}

/** Everything a machine is drawn from, turning pieces included, in one list (named parts first). */
export function allParts(shape: Shape): Part[] {
  return [...SHAPES[shape].parts, ...SHAPES[shape].spin.map(spinPart)];
}
