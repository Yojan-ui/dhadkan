// A machine-side control station on every machine: a post, a panel with a dial and buttons, and a three-tier
// stack light (the andon tower found on real shop floors). The dial's needle is the machine's live 1 s score
// against its own alarm level: green up to 0.85, amber to 1.0, orange past it. The lit tier is the machine's
// state from /api/state: green = sounds like itself (or still learning), amber = watch, red = alert; nothing
// lit = stopped or no signal. Steady: nothing blinks. The lenses are HDR so the bloom pass makes them glow.
import { useEffect, useLayoutEffect, useMemo } from "react";
import * as THREE from "three";
import type { Factory, Machine, Shape } from "../api";
import { twinState } from "../theme";
import { useKeyed } from "./fx";
import { GEO, machineMaterial } from "./geo";
import { partMatrix, type Geo } from "./layout";
import { disposeMesh, rigMesh, rigged, slots, type Item, type Motion, type Rig } from "./rig";

/** Where the station stands, beside each shape's footprint (machine-local x, z). */
const AT: Record<Shape, [number, number]> = {
  pump: [-0.62, -0.5],
  motor: [-0.78, -0.5],
  loom: [0.9, -0.4],
  mill: [-0.56, -0.38],
};
const TIER = 0.065;
const TOWER_Y = 1.02; // bottom of the tower
const LENS = [new THREE.Color("#2bd46a"), new THREE.Color("#ffb020"), new THREE.Color("#ff3b12")];

type V = [number, number, number];
const H = Math.PI / 2;
const DIAL: V = [0, 0.9, 0.06]; // centre of the dial's face
const R = 0.062;
/** Needle angle (from straight up, anticlockwise) at a score of v times the alarm level: 0 to 1.4 across the dial. */
const SWEEP = -3,
  FROM = 2.1;
const zone = (v: number) => (v < 0.849 ? "#3E9E6A" : v < 0.999 ? "#E3A23B" : "#FE5101");

interface Bit {
  g: Geo;
  p: V;
  s: V;
  r?: V;
  col: string;
  surf?: [number, number];
  mo?: Motion;
  fine?: boolean;
}
const STATION: Bit[] = [
  { g: "rbox", p: [0, 0.012, 0], s: [0.18, 0.024, 0.18], col: "#33312E" }, // foot
  { g: "cyl", p: [0, 0.39, 0], s: [0.045, 0.76, 0.045], col: "#2b2a28" }, // post
  { g: "rbox", p: [0, 0.86, 0], s: [0.21, 0.26, 0.1], col: "#55534e" }, // panel
  { g: "cyl", p: [0, 1.0, 0], s: [0.06, 0.05, 0.06], col: "#1d1c1b" }, // tower base
  { g: "drum", p: [0, TOWER_Y + TIER * 3 + 0.012, 0], s: [0.078, 0.03, 0.078], col: "#1d1c1b" }, // cap
  { g: "cyl", p: [0, 0.9, 0.05], s: [0.15, 0.016, 0.15], r: [H, 0, 0], col: "#1d1c1b" }, // dial bezel
  { g: "cyl", p: [0, 0.9, 0.054], s: [0.134, 0.012, 0.134], r: [H, 0, 0], col: "#D9D2C2", surf: [0.7, 0] }, // face
  ...Array.from({ length: 15 }, (_, k): Bit => {
    const v = k / 10,
      a = FROM + SWEEP * v,
      long = k % 5 === 0;
    return {
      g: "box",
      p: [
        -Math.sin(a) * (R - (long ? 0.009 : 0.006)),
        0.9 + Math.cos(a) * (R - (long ? 0.009 : 0.006)),
        DIAL[2],
      ],
      s: [0.008, long ? 0.018 : 0.012, 0.003],
      r: [0, 0, a],
      col: zone(v),
      surf: [0.6, 0],
      fine: true,
    };
  }),
  {
    g: "box",
    p: [0, 0.9 + 0.019, DIAL[2] + 0.004],
    s: [0.006, 0.058, 0.004],
    col: "#1d1c1b",
    mo: { k: "needle", axis: "z", at: DIAL, amp: SWEEP, ph: FROM },
  },
  {
    g: "cyl",
    p: [0, 0.9, DIAL[2] + 0.005],
    s: [0.016, 0.01, 0.016],
    r: [H, 0, 0],
    col: "#1d1c1b",
    fine: true,
  }, // hub
  {
    g: "cyl",
    p: [0.045, 0.785, 0.056],
    s: [0.045, 0.02, 0.045],
    r: [H, 0, 0],
    col: "#b8261a",
    surf: [0.4, 0],
  }, // stop
  {
    g: "cyl",
    p: [-0.045, 0.785, 0.053],
    s: [0.03, 0.014, 0.03],
    r: [H, 0, 0],
    col: "#2F6B49",
    surf: [0.4, 0],
    fine: true,
  },
  { g: "cyl", p: [0, 0.785, 0.053], s: [0.03, 0.014, 0.03], r: [H, 0, 0], col: "#1d1c1b", fine: true },
];

export function StackLights({
  machines,
  factories,
  pos,
  rig,
  lite,
}: {
  machines: Machine[];
  factories: Factory[];
  pos: Record<string, THREE.Vector3>;
  rig: Rig;
  lite: boolean;
}) {
  const built = useKeyed(`${lite}|${rig.size}|${machines.map((m) => m.id + m.shape).join()}`, () => {
    const at = slots(machines.length, factories.length);
    const by = new Map<Geo, Item[]>();
    const lenses: Item[] = [];
    machines.forEach((m, i) => {
      const b = pos[m.id];
      if (!b) return;
      const base = new THREE.Vector3(b.x + AT[m.shape][0], b.y, b.z + AT[m.shape][1]);
      const slot = at.station(i);
      STATION.forEach((d) => {
        if (lite && d.fine) return;
        const it: Item = {
          m: partMatrix(base, d),
          color: new THREE.Color(d.col),
          surf: d.surf ?? [0.45, 0.4],
          slot,
          base,
          mo: d.mo,
        };
        const l = by.get(d.g);
        if (l) l.push(it);
        else by.set(d.g, [it]);
      });
      for (let k = 0; k < 3; k++)
        lenses.push({
          m: partMatrix(base, { p: [0, TOWER_Y + TIER * (k + 0.5), 0], s: [0.07, TIER * 0.92, 0.07] }),
          color: LENS[k].clone(),
          surf: [0.5, 0],
          slot,
        });
    });
    const mat = rigged(machineMaterial(true), rig);
    const depth = lite ? null : rigged(new THREE.MeshDepthMaterial(), rig);
    const meshes = [...by].map(([g, items]) => rigMesh(GEO[g], items, mat, g === "box" ? null : depth));
    const lens = rigMesh(
      GEO.cyl,
      lenses,
      rigged(new THREE.MeshBasicMaterial({ toneMapped: false }), rig),
      null,
    );
    lens.receiveShadow = false;
    return { meshes, lens };
  });
  useEffect(
    () => () => {
      built.meshes.forEach(disposeMesh);
      disposeMesh(built.lens);
    },
    [built],
  );

  const list = machines.filter((m) => pos[m.id]);
  const states = list.map(twinState).join();
  const c = useMemo(() => new THREE.Color(), []);
  useLayoutEffect(() => {
    const l = built.lens;
    states.split(",").forEach((st, i) => {
      const lit = st === "normal" || st === "learning" ? 0 : st === "watch" ? 1 : st === "alert" ? 2 : -1;
      // steady light: the owner asked for no blinking, whatever the state
      const glow = st === "alert" ? 4.2 : st === "watch" ? 3.0 : 2.6;
      for (let k = 0; k < 3; k++)
        l.setColorAt(i * 3 + k, c.copy(LENS[k]).multiplyScalar(k === lit ? glow : 0.09));
    });
    if (l.instanceColor) l.instanceColor.needsUpdate = true;
  }, [built, states, c]);

  return (
    <group>
      {built.meshes.map((m) => (
        <primitive key={m.uuid} object={m} dispose={null} />
      ))}
      <primitive object={built.lens} dispose={null} />
    </group>
  );
}
