// People and traffic, for scale and life only (no data is drawn from them, and none is invented): two
// workers in each shed walk the aisle between the machine rows and stop to look a machine over now and then;
// when a machine in their shed is in alarm, one of them walks over and stays beside it. A forklift shuttles
// goods along the estate road, stops at each gate and lifts its load. Everything eases in and out (steps follow
// the distance walked, turns take time), so nobody slides, snaps round or jumps. Under reduced motion everyone
// stands still. Four instanced meshes in all.
import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Factory, Machine } from "../api";
import { ROAD, estateExtent, shedCenter } from "./layout";
import { MAX_DT } from "./rig";

/** A piece with its colour baked into its vertices, so a whole figure is one mesh and one material. */
export function tint(g: THREE.BufferGeometry, hex: string) {
  const q = g.index ? g.toNonIndexed() : g;
  q.deleteAttribute("uv");
  const c = new THREE.Color(hex);
  const n = q.attributes.position.count;
  const a = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) c.toArray(a, i * 3);
  q.setAttribute("color", new THREE.BufferAttribute(a, 3));
  return q;
}
export const model = (...g: THREE.BufferGeometry[]) => mergeGeometries(g, false);
export const box = (x: number, y: number, z: number, w: number, h: number, d: number, hex: string) =>
  tint(new THREE.BoxGeometry(w, h, d).translate(x, y, z), hex);

const SHIRT = "#5A5140",
  VEST = "#B5541C",
  BAND = "#A2946F",
  TROUSER = "#2E2A26",
  SKIN = "#8D6A52",
  HAT = "#B59A45",
  BOOT = "#191716";
const HIP = 0.335,
  SHOULDER = 0.575;
/** Everything above the hips but the arms, standing on the origin and facing +z. */
const TORSO = model(
  tint(new THREE.CapsuleGeometry(0.07, 0.15, 4, 12).scale(1, 1, 0.78).translate(0, 0.47, 0), SHIRT),
  tint(new THREE.CylinderGeometry(0.077, 0.08, 0.19, 14).scale(1, 1, 0.8).translate(0, 0.475, 0), VEST),
  tint(new THREE.CylinderGeometry(0.0785, 0.0785, 0.018, 14).scale(1, 1, 0.81).translate(0, 0.445, 0), BAND),
  tint(new THREE.CylinderGeometry(0.0778, 0.0778, 0.018, 14).scale(1, 1, 0.81).translate(0, 0.505, 0), BAND),
  tint(new THREE.CapsuleGeometry(0.06, 0.04, 3, 10).scale(1, 1, 0.8).translate(0, HIP + 0.02, 0), TROUSER),
  tint(new THREE.CylinderGeometry(0.024, 0.028, 0.05, 8).translate(0, 0.615, 0), SKIN),
  tint(new THREE.SphereGeometry(0.052, 14, 10).scale(0.92, 1.1, 1).translate(0, 0.672, 0.004), SKIN),
  tint(
    new THREE.SphereGeometry(0.062, 16, 8, 0, Math.PI * 2, 0, Math.PI / 2)
      .scale(1, 0.95, 1.06)
      .translate(0, 0.69, 0),
    HAT,
  ),
  tint(new THREE.CylinderGeometry(0.066, 0.068, 0.008, 16).scale(1, 1, 1.12).translate(0, 0.69, 0.008), HAT),
);
/** One leg and one arm, each hanging from the origin (the hip, the shoulder) so it can swing. */
const LEG = model(
  tint(new THREE.CapsuleGeometry(0.031, 0.23, 3, 9).translate(0, -0.15, 0), TROUSER),
  box(0, -0.315, 0.016, 0.052, 0.04, 0.1, BOOT),
);
const ARM = model(
  tint(new THREE.CapsuleGeometry(0.022, 0.17, 3, 8).translate(0, -0.095, 0), SHIRT),
  tint(new THREE.SphereGeometry(0.024, 8, 6).translate(0, -0.21, 0), SKIN),
);

const YELLOW = "#8A7A3A",
  STEEL = "#3A3833",
  TYRE = "#1C1A18";
/** The forklift facing +z: chassis, counterweight, seat, overhead guard, mast. */
const TRUCK = model(
  box(0, 0.17, -0.02, 0.36, 0.14, 0.56, YELLOW),
  box(0, 0.27, -0.22, 0.34, 0.12, 0.22, YELLOW),
  tint(
    new THREE.CylinderGeometry(0.17, 0.17, 0.24, 18, 1, false, Math.PI, Math.PI).translate(0, 0.2, -0.3),
    STEEL,
  ),
  box(0, 0.35, -0.2, 0.2, 0.05, 0.18, "#22201E"), // seat
  box(0, 0.43, -0.29, 0.2, 0.17, 0.04, "#22201E"),
  box(0, 0.3, 0.17, 0.3, 0.16, 0.05, YELLOW), // dash
  tint(new THREE.TorusGeometry(0.05, 0.008, 6, 16).rotateX(-1.1).translate(0, 0.41, 0.09), "#22201E"), // wheel
  ...[-0.16, 0.16].flatMap((x) => [
    box(x, 0.52, 0.15, 0.022, 0.48, 0.022, STEEL),
    box(x, 0.52, -0.3, 0.022, 0.48, 0.022, STEEL),
    box(x, 0.77, -0.075, 0.022, 0.022, 0.47, STEEL),
  ]),
  ...[-0.12, -0.06, 0, 0.06, 0.12].map((x) => box(x, 0.77, -0.075, 0.014, 0.014, 0.45, STEEL)),
  ...[-0.12, 0.12].map((x) => box(x, 0.46, 0.29, 0.04, 0.8, 0.045, STEEL)), // mast
  box(0, 0.85, 0.29, 0.28, 0.03, 0.04, STEEL),
);
/** What the mast lifts: carriage, forks, a pallet and its load. */
const LOAD = model(
  box(0, 0.14, 0.33, 0.3, 0.14, 0.03, STEEL),
  ...[-0.09, 0.09].map((x) => box(x, 0.06, 0.5, 0.04, 0.016, 0.34, STEEL)),
  ...[-0.15, 0, 0.15].map((x) => box(x, 0.085, 0.5, 0.045, 0.035, 0.32, "#4A3B2A")),
  ...[-0.12, 0, 0.12].map((z) => box(0, 0.11, 0.5 + z, 0.38, 0.015, 0.08, "#5A4833")),
  box(-0.09, 0.2, 0.5, 0.17, 0.16, 0.28, "#6B5A44"),
  box(0.09, 0.19, 0.5, 0.17, 0.14, 0.28, "#5F503D"),
  box(0, 0.33, 0.49, 0.2, 0.12, 0.2, "#6B5A44"),
);
export const WHEEL = model(
  tint(new THREE.CylinderGeometry(0.08, 0.08, 0.06, 18).rotateZ(Math.PI / 2), TYRE),
  ...[0, 1].map((k) => tint(new THREE.BoxGeometry(0.066, 0.1, 0.024).rotateX((k * Math.PI) / 2), YELLOW)),
);

const _m = new THREE.Matrix4();
const _q = new THREE.Quaternion();
const _p = new THREE.Quaternion();
const _v = new THREE.Vector3();
const _one = new THREE.Vector3(1, 1, 1);
const X = new THREE.Vector3(1, 0, 0);
const Y = new THREE.Vector3(0, 1, 0);

/** Turn `from` towards `to` (radians) by the shortest way, a fraction k of the gap. */
const turnTo = (from: number, to: number, k: number) => {
  const d = Math.atan2(Math.sin(to - from), Math.cos(to - from));
  return from + d * k;
};

/** Cloth and skin that never glare: a worker who steps past the light over an alert must not flash white. */
function cloth() {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.82 });
  m.onBeforeCompile = (sh) => {
    sh.fragmentShader = sh.fragmentShader.replace(
      "#include <opaque_fragment>",
      "outgoingLight = min(outgoingLight, diffuseColor.rgb * 1.6);\n#include <opaque_fragment>",
    );
  };
  m.customProgramCacheKey = () => "dk-cloth";
  return m;
}

interface Walker {
  fi: number;
  k: number;
  x: number;
  z: number;
  cx: number;
  heading: number;
  /** distance walked, m: the legs swing with it */
  walked: number;
  /** 0 standing .. 1 walking; 0 arms down .. 1 looking a machine over */
  gait: number;
  work: number;
}
const LANE = [-0.09, 0.19]; // two lanes, so they pass without touching

export function Life({
  factories,
  machines,
  pos,
  reduced,
  lite,
}: {
  factories: Factory[];
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
  lite: boolean;
}) {
  const n = factories.length;
  const walkers = useMemo<Walker[]>(
    () =>
      factories.flatMap((_, fi) =>
        [0, 1].map((k) => {
          const cx = shedCenter(fi, n).x;
          return { fi, k, cx, x: cx + (k ? 1.2 : -1.2), z: LANE[k], heading: 0, walked: 0, gait: 0, work: 0 };
        }),
      ),
    [factories, n],
  );
  const torso = useRef<THREE.InstancedMesh>(null);
  const legs = useRef<THREE.InstancedMesh>(null);
  const arms = useRef<THREE.InstancedMesh>(null);
  const skin = useMemo(() => cloth(), []);
  const alarmIn = useMemo(() => {
    const out: Record<string, string> = {};
    for (const m of machines)
      if ((m.status === "alarm" || m.status === "early_match") && pos[m.id]) out[m.factory] ??= m.id;
    return out;
  }, [machines, pos]);

  useFrame(({ clock }, raw) => {
    const dt = Math.min(raw, MAX_DT);
    const t = clock.elapsedTime;
    const T = torso.current,
      L = legs.current,
      A = arms.current;
    if (!T || !L || !A) return;
    walkers.forEach((wk, i) => {
      const alarm = wk.k === 0 ? alarmIn[factories[wk.fi].id] : undefined;
      let gx: number, gz: number, face: number, busy: number;
      if (alarm) {
        const p = pos[alarm];
        const back = p.z < 0; // which row: he stands in the aisle beside it, facing it
        gx = p.x + 0.35;
        gz = p.z + (back ? 0.78 : -0.78);
        face = back ? Math.PI : 0;
        busy = 1;
      } else {
        // walk the aisle end to end, pausing at each end (a slow square wave through a smoothstep)
        const ph = (t * 0.07 + wk.k * 0.5 + wk.fi * 0.21) % 1;
        const s = ph < 0.38 ? ph / 0.38 : ph < 0.5 ? 1 : ph < 0.88 ? 1 - (ph - 0.5) / 0.38 : 0;
        const e = s * s * (3 - 2 * s);
        gx = wk.cx - 2.0 + e * 4.0;
        gz = LANE[wk.k];
        face = wk.k ? 0 : Math.PI; // pausing, each looks at the row on his side
        busy = 0.55;
      }
      const dx = gx - wk.x,
        dz = gz - wk.z;
      const dist = Math.hypot(dx, dz);
      const v = reduced ? 0 : Math.min(dist / Math.max(dt, 1e-3), 0.55, dist * 2.5 + 0.02);
      const moving = v > 0.05;
      if (moving) {
        wk.x += (dx / dist) * v * dt;
        wk.z += (dz / dist) * v * dt;
        wk.walked += v * dt;
      }
      const near = 1 - Math.exp(-dt * 6);
      wk.gait += ((moving ? Math.min(1, v / 0.4) : 0) - wk.gait) * near;
      wk.work += ((moving ? 0 : busy) - wk.work) * near * 0.6;
      wk.heading = reduced ? face : turnTo(wk.heading, moving ? Math.atan2(dx, dz) : face, near);
      const stride = wk.walked * 15; // two steps every 0.42 m
      const swing = Math.sin(stride) * 0.55 * wk.gait;
      const y = 0.12 + Math.abs(Math.cos(stride)) * 0.012 * wk.gait;
      _q.setFromAxisAngle(Y, wk.heading);
      _p.setFromAxisAngle(X, 0.05 * wk.gait + 0.16 * wk.work); // leans into the walk, and over the machine
      _p.premultiply(_q);
      T.setMatrixAt(i, _m.compose(_v.set(wk.x, y, wk.z), _p, _one));
      const c = Math.cos(wk.heading),
        s = Math.sin(wk.heading);
      const lean = Math.sin(0.05 * wk.gait + 0.16 * wk.work) * SHOULDER;
      for (const side of [0, 1] as const) {
        const w = side ? 1 : -1;
        _p.setFromAxisAngle(X, w * swing).premultiply(_q);
        L.setMatrixAt(
          i * 2 + side,
          _m.compose(_v.set(wk.x + c * w * 0.037, y + HIP, wk.z - s * w * 0.037), _p, _one),
        );
        // arms swing against the legs; looking a machine over, they come up and move a little, slowly
        const reach = -wk.work * (1.15 + 0.1 * w + 0.12 * Math.sin(t * 1.3 + i * 2 + side * 1.7));
        _p.setFromAxisAngle(X, -w * swing * 0.8 + reach).premultiply(_q);
        A.setMatrixAt(
          i * 2 + side,
          _m.compose(
            _v.set(wk.x + c * w * 0.092 + s * lean, y + SHOULDER, wk.z - s * w * 0.092 + c * lean),
            _p,
            _one,
          ),
        );
      }
    });
    T.instanceMatrix.needsUpdate = L.instanceMatrix.needsUpdate = A.instanceMatrix.needsUpdate = true;
  });

  const each = { castShadow: !lite, receiveShadow: true, frustumCulled: false, dispose: null };
  return (
    <group>
      <instancedMesh ref={torso} args={[TORSO, skin, walkers.length]} {...each} />
      <instancedMesh ref={legs} args={[LEG, skin, walkers.length * 2]} {...each} />
      <instancedMesh ref={arms} args={[ARM, skin, walkers.length * 2]} {...each} />
      <Forklift n={n} reduced={reduced} lite={lite} />
    </group>
  );
}

const V_MAX = 0.75,
  ACCEL = 0.5;
const LIFT_S = 4, // at a gate: raise the load, hold, lower it
  TURN_S = 2.2;
const smooth = (u: number) => {
  const k = Math.min(1, Math.max(0, u));
  return k * k * (3 - 2 * k);
};

/** A forklift with a pallet, driving between the sheds' gates along the near lane of the road. */
function Forklift({ n, reduced, lite }: { n: number; reduced: boolean; lite: boolean }) {
  const truck = useRef<THREE.Group>(null);
  const load = useRef<THREE.Mesh>(null);
  const wheels = useRef<THREE.InstancedMesh>(null);
  const paint = useMemo(
    () => new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.55, metalness: 0.15 }),
    [],
  );
  const ext = estateExtent(n);
  // where it stops: each gate, and the two ends of the road where it turns round
  const stops = useMemo(
    () => [ext.minX + 1.6, ...Array.from({ length: n }, (_, i) => shedCenter(i, n).x), ext.maxX - 1.2],
    [ext.minX, ext.maxX, n],
  );
  const z = ROAD.z - 0.74; // hugs the kerb, clear of the technician's route
  const st = useRef({
    x: stops[0],
    v: 0,
    dir: 1,
    next: 1,
    mode: "drive" as "drive" | "lift" | "turn",
    t: 0,
    roll: 0,
  });
  useFrame((_, raw) => {
    const g = truck.current,
      w = wheels.current,
      l = load.current;
    if (!g || !w || !l) return;
    const dt = Math.min(raw, MAX_DT);
    const s = st.current;
    if (!reduced) {
      s.t += dt;
      if (s.mode === "drive") {
        const left = Math.abs(stops[s.next] - s.x);
        // speeds up gently and brakes so that it is still exactly at the stop
        s.v = Math.min(V_MAX, s.v + ACCEL * dt, Math.sqrt(2 * ACCEL * left) + 0.01);
        const go = Math.min(left, s.v * dt);
        s.x += s.dir * go;
        s.roll += go / 0.08;
        if (left - go < 0.004) {
          s.v = 0;
          s.t = 0;
          s.mode = s.next === 0 || s.next === stops.length - 1 ? "turn" : "lift";
        }
      } else if (s.mode === "lift" && s.t > LIFT_S) {
        s.mode = "drive";
        s.next += s.dir;
      } else if (s.mode === "turn" && s.t > TURN_S) {
        s.mode = "drive";
        s.dir = -s.dir;
        s.next += s.dir;
      }
    }
    const turned = s.mode === "turn" ? smooth(s.t / TURN_S) : 0;
    g.position.set(s.x, 0.02, z);
    g.rotation.y = (s.dir > 0 ? Math.PI / 2 : -Math.PI / 2) - turned * Math.PI * s.dir;
    l.position.y =
      s.mode === "lift" ? 0.34 * smooth(s.t / 1.4) * (1 - smooth((s.t - LIFT_S + 1.4) / 1.4)) : 0;
    _q.setFromAxisAngle(X, s.roll);
    [-0.19, 0.19].forEach((x, i) =>
      [-0.24, 0.17].forEach((zz, j) => w.setMatrixAt(i * 2 + j, _m.compose(_v.set(x, 0.08, zz), _q, _one))),
    );
    w.instanceMatrix.needsUpdate = true;
  });
  return (
    <group ref={truck} position={[stops[0], 0.02, z]} rotation={[0, Math.PI / 2, 0]}>
      <mesh geometry={TRUCK} material={paint} castShadow={!lite} receiveShadow dispose={null} />
      <mesh ref={load} geometry={LOAD} material={paint} castShadow={!lite} dispose={null} />
      <instancedMesh ref={wheels} args={[WHEEL, paint, 4]} frustumCulled={false} dispose={null} />
      {/* the driver, sitting: the same figure, sunk into the seat */}
      <mesh geometry={TORSO} material={paint} position={[0, 0.05, -0.2]} dispose={null} />
    </group>
  );
}
