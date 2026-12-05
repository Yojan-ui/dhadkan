// The estate as a handful of instanced meshes: machine parts (box / cylinder / cone), shed
// structure, turning pulleys and spokes, belts, and an invisible hit box per machine.
// Machines shake with the live anomaly score of the 1 s window under the play cursor; pulleys, fans,
// impellers and belts turn at the machine type's ASSUMED nameplate speed (meta.nominal_rpm), scaled down to
// read on screen. A machine the backend reports as STOPPED spins down and stays still; a lost sensor keeps
// its last known state (the label says so).
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Select } from "@react-three/postprocessing";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { store, type Factory, type Machine } from "../api";
import { isRunning } from "../theme";
import { useKeyed } from "./fx";
import { FaultGlow, Flows } from "./MachineFx";
import { occluders } from "./labels";
import {
  ACCENT,
  PAINT,
  SHAPES,
  beltRuns,
  bladeMatrix,
  discMatrix,
  partMatrix,
  type Geo,
  type Paint,
  type Part,
} from "./layout";

const GEOS: Record<Geo, THREE.BufferGeometry> = {
  box: new THREE.BoxGeometry(1, 1, 1),
  cyl: new THREE.CylinderGeometry(0.5, 0.5, 1, 24),
  cone: new THREE.CylinderGeometry(0.5, 0.18, 1, 20),
};
const SPIN_GEO = new THREE.CylinderGeometry(0.5, 0.5, 1, 18);
const VIS_SPEED = 0.025; // on-screen turn rate = nameplate rpm x this (1440 rpm -> 3.8 rad/s)
const RISE_S = 0.5,
  STAGGER_S = 0.12,
  RISE_DEPTH = 3;
const easeOut = (t: number) => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);

const _anim: Part = { g: "box", p: [0, 0, 0], s: [1, 1, 1], c: "iron" };
const AX = { x: 0, y: 1, z: 2 } as const;
/** A moving part at drive angle `a`: a slide adds to `off`, a fill scales it up from the floor and restarts. */
export function animate(part: Part, a: number, off: THREE.Vector3): Part {
  const an = part.anim;
  if (!an) return part;
  if (an.kind === "slide") {
    off.setComponent(
      AX[an.axis],
      off.getComponent(AX[an.axis]) + an.amp * Math.sin(a * an.ratio + (an.phase ?? 0)),
    );
    return part;
  }
  const u = ((((a * an.ratio) / (2 * Math.PI)) % 1) + 1) % 1;
  const f = 1 - an.amp + an.amp * u;
  _anim.g = part.g;
  _anim.c = part.c;
  _anim.r = part.r;
  _anim.s = [part.s[0], part.s[1] * f, part.s[2]];
  _anim.p = [part.p[0], part.p[1] - (part.s[1] * (1 - f)) / 2, part.p[2]];
  return _anim;
}

interface Inst {
  mi: number; // machine index
  fi: number; // factory index (for the entrance)
  part: Part;
  base: THREE.Vector3;
  color: THREE.Color;
}

const BELT_VS = /* glsl */ `
attribute float aLen; attribute float aSpeed;
varying vec2 vUv; varying float vLen; varying float vSpeed;
void main() {
  vUv = uv; vLen = aLen; vSpeed = aSpeed;
  gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
}`;
const BELT_FS = /* glsl */ `
uniform float uTime;
varying vec2 vUv; varying float vLen; varying float vSpeed;
void main() {
  float stripe = step(0.82, fract(vUv.x * vLen * 9.0 - uTime * vSpeed * 9.0));
  gl_FragColor = vec4(mix(vec3(0.13, 0.12, 0.11), vec3(0.42, 0.40, 0.37), stripe), 1.0);
}`;

interface Props {
  machines: Machine[];
  factories: Factory[];
  pos: Record<string, THREE.Vector3>;
  rpm: Record<string, number>;
  hover: string | null;
  selected: string | null;
  reduced: boolean;
  /** per factory: inside a scheduled power cut (everything coasts to a stop) */
  cuts: boolean[];
  /** the machine shown in X-ray (its solid parts are hidden here) */
  xray?: string | null;
  onHover: (id: string | null) => void;
  onPick: (id: string) => void;
  onInspect: (id: string) => void;
}

export function Machines({
  machines,
  factories,
  pos,
  rpm,
  hover,
  selected,
  reduced,
  cuts,
  xray = null,
  onHover,
  onPick,
  onInspect,
}: Props) {
  const box = useRef<THREE.InstancedMesh>(null);
  const cyl = useRef<THREE.InstancedMesh>(null);
  const cone = useRef<THREE.InstancedMesh>(null);
  const refs = useMemo(() => ({ box, cyl, cone }), []);
  const discs = useRef<THREE.InstancedMesh>(null);
  const spokes = useRef<THREE.InstancedMesh>(null);
  const belts = useRef<THREE.InstancedMesh>(null);
  const hit = useRef<THREE.InstancedMesh>(null);
  const live = useRef<number[]>([]);
  const born = useRef<number | null>(null);
  const settled = useRef(false);

  const fIndex = useMemo(() => Object.fromEntries(factories.map((f, i) => [f.id, i])), [factories]);
  const shapeKey = machines.map((m) => m.id + m.shape).join() + factories.map((f) => f.id).join();
  const insts = useKeyed(shapeKey, () => {
    const by: Record<Geo, Inst[]> = { box: [], cyl: [], cone: [] };
    machines.forEach((m, mi) => {
      const base = pos[m.id];
      if (!base) return;
      const fi = fIndex[m.factory] ?? 0;
      SHAPES[m.shape].parts.forEach((part) => {
        const paint = part.c === "accent" ? ACCENT[m.shape] : PAINT[part.c as Exclude<Paint, "accent">];
        by[part.g].push({ mi, fi, part, base, color: new THREE.Color(paint) });
      });
    });
    return by;
  });
  const spinners = useKeyed(shapeKey, () =>
    machines.flatMap((m, mi) =>
      pos[m.id]
        ? SHAPES[m.shape].spin.map((s) => ({ mi, fi: fIndex[m.factory] ?? 0, s, base: pos[m.id], m }))
        : [],
    ),
  );
  const bladeList = useKeyed(shapeKey, () =>
    spinners.flatMap((it, si) => Array.from({ length: it.s.blades ?? 1 }, (_, k) => ({ si, k }))),
  );
  const beltList = useKeyed(shapeKey, () =>
    machines.flatMap((m, mi) =>
      pos[m.id]
        ? SHAPES[m.shape].belts.map(([a, b]) => ({
            mi,
            fi: fIndex[m.factory] ?? 0,
            a: SHAPES[m.shape].spin[a],
            b: SHAPES[m.shape].spin[b],
            base: pos[m.id],
            m,
          }))
        : [],
    ),
  );

  const beltGeo = useMemo(() => {
    const g = new THREE.BoxGeometry(1, 1, 1);
    const n = Math.max(1, beltList.length * 2);
    g.setAttribute("aLen", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    g.setAttribute("aSpeed", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    return g;
  }, [beltList.length]);
  const beltMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: BELT_VS,
        fragmentShader: BELT_FS,
        uniforms: { uTime: { value: 0 } },
      }),
    [],
  );

  // colours: hovered / selected machine a touch lighter
  useLayoutEffect(() => {
    const lift = new THREE.Color("#ffffff");
    const GREY = new THREE.Color("#6A6D72");
    (Object.keys(insts) as Geo[]).forEach((g) => {
      const mesh = refs[g].current;
      if (!mesh) return;
      insts[g].forEach((it, i) => {
        const id = machines[it.mi].id;
        const c = it.color.clone();
        if (id === hover || id === selected) c.lerp(lift, 0.18);
        if (machines[it.mi].operating?.sensor === "lost") c.lerp(GREY, 0.45); // keeps its last motion, greyed
        mesh.setColorAt(i, c);
      });
      mesh.count = insts[g].length;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    });
    const h = hit.current;
    if (h) {
      machines.forEach((m, i) => {
        const p = pos[m.id] ?? new THREE.Vector3();
        h.setMatrixAt(
          i,
          new THREE.Matrix4().compose(
            new THREE.Vector3(p.x, p.y + 0.6, p.z),
            new THREE.Quaternion(),
            new THREE.Vector3(2.1, 1.4, 1.2),
          ),
        );
      });
      h.count = machines.length;
      h.instanceMatrix.needsUpdate = true;
      h.computeBoundingSphere();
    }
    settled.current = false;
  }, [insts, hover, selected, machines, pos, refs]);

  // the estate's meshes hide labels that sit behind them
  useEffect(() => {
    const meshes = [box.current, cyl.current, cone.current].filter(
      (m): m is THREE.InstancedMesh => m !== null,
    );
    meshes.forEach((m) => occluders.add(m));
    return () => meshes.forEach((m) => occluders.delete(m));
  }, [insts]);

  const off = useMemo(() => new THREE.Vector3(), []);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const offs = useRef<THREE.Vector3[]>([]); // each machine's shake this frame (read by the glow and the flows)
  const drive = useRef<number[]>([]); // each machine's motor angle on screen (radians), eased with its speed
  const hiddenMi = xray ? machines.findIndex((m) => m.id === xray) : -1;
  const motorW = (m: Machine) => ((rpm[m.type] ?? 0) / 60) * 2 * Math.PI * VIS_SPEED;
  const angle = useRef<number[]>([]);
  const speed = useRef<number[]>([]); // 0 stopped .. 1 running, eased
  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    if (born.current === null) born.current = t;
    const t0 = born.current;
    const rise = (fi: number) =>
      reduced ? 0 : -RISE_DEPTH * (1 - easeOut((t - t0 - fi * STAGGER_S) / RISE_S));
    const entering = !reduced && t - t0 < RISE_S + STAGGER_S * factories.length + 0.1;
    const k = 1 - Math.exp(-dt * 4); // eased: the shake never jitters with the 2 Hz frames
    const coast = 1 - Math.exp(-dt * 1.4); // a motor spins down (and up) over about two seconds
    const amp = machines.map((m, i) => {
      const run = isRunning(m) && !cuts[fIndex[m.factory] ?? 0] ? 1 : 0;
      speed.current[i] = (speed.current[i] ?? run) + (run - (speed.current[i] ?? run)) * coast;
      const target = store.frame[m.id]?.risk ?? 0; // live only: a stopped or silent machine has no frame
      live.current[i] = (live.current[i] ?? 0) + (target - (live.current[i] ?? 0)) * k;
      // almost still while healthy (0.6-0.85 of its own alarm level), a clear rattle past 1.0
      const a = 0.002 + 0.045 * THREE.MathUtils.smoothstep(live.current[i], 0.85, 1.15);
      drive.current[i] = (drive.current[i] ?? 0) + (reduced ? 0 : motorW(m) * speed.current[i] * dt);
      return reduced ? 0 : a * speed.current[i];
    });
    const shake = (mi: number, fi: number) => {
      const a = amp[mi];
      const s = mi * 7.13;
      return off.set(
        a * Math.sin(t * 47 + s) * Math.sin(t * 3.1 + s),
        rise(fi) + a * 0.4 * Math.sin(t * 59 + s * 2),
        a * Math.sin(t * 53 + s * 3),
      );
    };
    machines.forEach((m, mi) => {
      (offs.current[mi] ??= new THREE.Vector3()).copy(shake(mi, fIndex[m.factory] ?? 0));
    });
    (Object.keys(insts) as Geo[]).forEach((g) => {
      const mesh = refs[g].current;
      if (!mesh) return;
      insts[g].forEach((it, i) => {
        shake(it.mi, it.fi);
        if (hiddenMi === it.mi) {
          mesh.setMatrixAt(i, tmp.makeScale(0, 0, 0)); // drawn by the X-ray view instead
          return;
        }
        mesh.setMatrixAt(i, partMatrix(it.base, animate(it.part, drive.current[it.mi] ?? 0, off), off, tmp));
      });
      mesh.instanceMatrix.needsUpdate = true;
      if (!entering && !settled.current) mesh.computeBoundingSphere();
    });
    if (!entering) settled.current = true;

    const d = discs.current,
      sp = spokes.current;
    if (d && sp) {
      spinners.forEach((it, i) => {
        const w = motorW(it.m) * it.s.ratio * speed.current[it.mi];
        angle.current[i] = ((angle.current[i] ?? 0) + (reduced ? 0 : w * dt)) % (Math.PI * 2);
        if (it.mi === hiddenMi) d.setMatrixAt(i, tmp.makeScale(0, 0, 0));
        else d.setMatrixAt(i, discMatrix(it.base, it.s, angle.current[i], shake(it.mi, it.fi), tmp));
      });
      bladeList.forEach(({ si, k }, j) => {
        const it = spinners[si];
        if (it.mi === hiddenMi) sp.setMatrixAt(j, tmp.makeScale(0, 0, 0));
        else sp.setMatrixAt(j, bladeMatrix(it.base, it.s, angle.current[si], k, shake(it.mi, it.fi), tmp));
      });
      d.count = spinners.length;
      sp.count = bladeList.length;
      d.instanceMatrix.needsUpdate = sp.instanceMatrix.needsUpdate = true;
    }
    const b = belts.current;
    if (b) {
      const lenA = beltGeo.getAttribute("aLen") as THREE.InstancedBufferAttribute;
      const spdA = beltGeo.getAttribute("aSpeed") as THREE.InstancedBufferAttribute;
      const scale = new THREE.Vector3();
      beltList.forEach((it, i) => {
        const runs = beltRuns(it.base, it.a, it.b, shake(it.mi, it.fi));
        const surface =
          ((rpm[it.m.type] ?? 0) / 60) * 2 * Math.PI * VIS_SPEED * it.a.radius * speed.current[it.mi]; // belt speed on screen
        runs.forEach((mtx, j) => {
          b.setMatrixAt(i * 2 + j, it.mi === hiddenMi ? tmp.makeScale(0, 0, 0) : mtx);
          lenA.setX(i * 2 + j, scale.setFromMatrixScale(mtx).x);
          spdA.setX(i * 2 + j, reduced ? 0 : (j ? -1 : 1) * surface);
        });
      });
      b.count = beltList.length * 2;
      b.instanceMatrix.needsUpdate = true;
      lenA.needsUpdate = spdA.needsUpdate = true;
      beltMat.uniforms.uTime.value = t;
    }
  });

  const mat = useMemo(() => new THREE.MeshStandardMaterial({ roughness: 0.55, metalness: 0.3 }), []);
  const steel = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#A7ACB2", roughness: 0.35, metalness: 0.7 }),
    [],
  );
  const spokeMat = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#3A3734", roughness: 0.6, metalness: 0.4 }),
    [],
  );
  return (
    <group>
      {(Object.keys(GEOS) as Geo[]).map((g) => (
        <instancedMesh
          key={g}
          ref={refs[g]}
          args={[GEOS[g], mat, Math.max(1, insts[g].length)]}
          castShadow
          receiveShadow
          frustumCulled={false}
        />
      ))}
      <instancedMesh
        ref={discs}
        args={[SPIN_GEO, steel, Math.max(1, spinners.length)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={spokes}
        args={[GEOS.box, spokeMat, Math.max(1, bladeList.length)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={belts}
        args={[beltGeo, beltMat, Math.max(1, beltList.length * 2)]}
        frustumCulled={false}
      />
      <instancedMesh
        ref={hit}
        args={[GEOS.box, undefined, Math.max(1, machines.length)]}
        onPointerMove={(e) => {
          e.stopPropagation();
          if (e.instanceId != null) onHover(machines[e.instanceId].id);
        }}
        onPointerOut={() => onHover(null)}
        onClick={(e) => {
          e.stopPropagation();
          if (e.instanceId != null) onPick(machines[e.instanceId].id);
        }}
        onDoubleClick={(e) => {
          e.stopPropagation();
          if (e.instanceId != null) onInspect(machines[e.instanceId].id);
        }}
      >
        <meshBasicMaterial visible={false} />
      </instancedMesh>
      <OutlineProxies machines={machines} pos={pos} />
      <FaultGlow machines={machines} pos={pos} offs={offs} reduced={reduced} skip={xray} />
      <Flows machines={machines} pos={pos} offs={offs} cuts={cuts} fIndex={fIndex} reduced={reduced} />
    </group>
  );
}

/** One merged copy of each alerting machine, never drawn itself, so the outline effect can trace it. */
function OutlineProxies({ machines, pos }: { machines: Machine[]; pos: Record<string, THREE.Vector3> }) {
  const alerting = machines.filter((m) => (m.status === "alarm" || m.status === "early_match") && pos[m.id]);
  const key = alerting.map((m) => m.id).join();
  const geos = useKeyed(key, () =>
    alerting.map((m) => {
      const zero = new THREE.Vector3();
      const parts = SHAPES[m.shape].parts.map((p) =>
        GEOS[p.g].clone().applyMatrix4(partMatrix(zero, p, zero)),
      );
      return { id: m.id, geo: mergeGeometries(parts, false) };
    }),
  );
  const mat = useMemo(() => new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }), []);
  return (
    <Select enabled>
      {geos.map(({ id, geo }) => (
        <mesh key={id} geometry={geo} material={mat} position={pos[id].toArray()} />
      ))}
    </Select>
  );
}
