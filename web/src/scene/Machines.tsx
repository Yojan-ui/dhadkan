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
import { ANATOMY } from "../machine/anatomy";
import { GEO, SURFACE, machineMaterial } from "./geo";
import { useKeyed } from "./fx";
import { occluders } from "./labels";
import {
  ACCENT,
  PAINT,
  SHAPES,
  SHED,
  beltRuns,
  bladeMatrix,
  discMatrix,
  partMatrix,
  ringMatrix,
  shedCenter,
  type Geo,
  type Paint,
  type Part,
} from "./layout";

const GEOS = GEO;
const GEO_KEYS = Object.keys(GEO) as Geo[];
const HUB_GEO = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
const RING_GEO = new THREE.TorusGeometry(0.4, 0.035, 8, 40).rotateX(Math.PI / 2); // a belt bedded in the groove
const BLADE_GEO = new THREE.BoxGeometry(1, 1, 1);
const VIS_SPEED = 0.025; // on-screen turn rate = nameplate rpm x this (1440 rpm -> 3.8 rad/s)
const RISE_S = 0.5,
  STAGGER_S = 0.12,
  RISE_DEPTH = 3;
const easeOut = (t: number) => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);

interface Inst {
  mi: number; // machine index, -1 = shed structure
  roof?: boolean; // roof frame (hidden when the camera is inside a shed)
  fi: number; // factory index (for the entrance)
  part: Part;
  base: THREE.Vector3;
  color: THREE.Color;
  surf: [number, number];
  /** a bearing housing: glows when the machine runs hot past its alarm level */
  heat?: boolean;
}

const SHED_COLORS = { floor: "#2B2A28", wall: "#3B3A37", post: "#4A4844", truss: "#57544F" };

function shedParts(fi: number, n: number): Inst[] {
  const c = shedCenter(fi, n);
  const { w, d, wall, roof } = SHED;
  const out: Inst[] = [];
  let overhead = false; // parts hidden with the roof when the camera is inside a bay
  const box = (
    p: [number, number, number],
    s: [number, number, number],
    col: string,
    r?: [number, number, number],
  ) =>
    out.push({
      mi: -1,
      fi,
      part: { g: "box", p, s, r, c: "iron" },
      base: c,
      color: new THREE.Color(col),
      surf: col === SHED_COLORS.floor ? [0.4, 0.0] : [0.55, 0.5], // epoxy floor; painted steel
      roof: overhead || p[1] >= roof - 0.01,
    });
  box([0, 0.06, 0], [w, 0.12, d], SHED_COLORS.floor);
  box([0, 0.12 + wall / 2, -d / 2], [w, wall, 0.12], SHED_COLORS.wall);
  box([-w / 2, 0.12 + wall / 2, 0], [0.12, wall, d], SHED_COLORS.wall);
  box([w / 2, 0.12 + wall / 2, 0], [0.12, wall, d], SHED_COLORS.wall);
  box([-w * 0.33, 0.12 + wall / 2, d / 2], [w * 0.34, wall, 0.12], SHED_COLORS.wall); // front, with the door gap
  box([w * 0.33, 0.12 + wall / 2, d / 2], [w * 0.34, wall, 0.12], SHED_COLORS.wall);
  for (const x of [-w / 2, 0, w / 2])
    for (const z of [-d / 2, d / 2]) box([x, roof / 2, z], [0.13, roof, 0.13], SHED_COLORS.post);
  for (const z of [-d / 2, d / 2]) box([0, roof, z], [w + 0.1, 0.1, 0.1], SHED_COLORS.truss); // eaves
  const rise = 0.7,
    half = d / 2,
    len = Math.hypot(half, rise),
    tilt = Math.atan2(rise, half);
  box([0, roof + rise, 0], [w + 0.1, 0.1, 0.1], SHED_COLORS.truss); // ridge
  for (const x of [-w / 2, 0, w / 2]) {
    box([x, roof + rise / 2, -half / 2], [0.08, 0.08, len], SHED_COLORS.truss, [tilt, 0, 0]);
    box([x, roof + rise / 2, half / 2], [0.08, 0.08, len], SHED_COLORS.truss, [-tilt, 0, 0]);
  }
  // steel: crane runway beams on the long walls, a crane bridge with its hoist, a cable tray and an
  // electrical panel on the back wall, and walkway markings on the floor (static scenery, no data)
  const rail = roof - 0.32;
  overhead = true;
  for (const z of [-d / 2 + 0.12, d / 2 - 0.12]) {
    box([0, rail, z], [w - 0.1, 0.14, 0.1], SHED_COLORS.truss);
    box([0, rail + 0.08, z], [w - 0.1, 0.02, 0.16], SHED_COLORS.truss);
  }
  const cx = w / 2 - 0.35; // crane parked at the end of the bay, out of the line of sight
  box([cx, rail + 0.13, 0], [0.12, 0.12, d - 0.2], "#5A4E2C"); // crane bridge (muted yellow)
  box([cx, rail - 0.02, 0.2], [0.22, 0.14, 0.2], "#4B4F55"); // hoist
  box([cx, rail - 0.45, 0.2], [0.012, 0.7, 0.012], "#2A2C30"); // hoist rope
  box([cx, rail - 0.82, 0.2], [0.08, 0.06, 0.05], "#4B4F55"); // hook block
  box([0, roof - 0.62, -d / 2 + 0.12], [w - 0.4, 0.04, 0.22], "#3C4046"); // cable tray
  overhead = false;
  box([-w / 2 + 0.12, 0.62, -0.2], [0.08, 0.7, 0.42], "#2F3237"); // electrical panel on the side wall
  box([-w / 2 + 0.17, 0.78, -0.2], [0.012, 0.08, 0.3], "#55595F");
  for (const z of [-0.42, 0.5]) box([0, 0.125, z], [w - 0.5, 0.004, 0.035], "#6E6233"); // walkway between the machine rows
  return out;
}

/** A rubber V-belt, lit like everything else, with printed marks that travel at the belt's speed. */
function beltMaterial(uTime: { value: number }) {
  const m = new THREE.MeshStandardMaterial({ color: "#1b1a19", roughness: 0.78, metalness: 0 });
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = uTime;
    sh.vertexShader = sh.vertexShader
      .replace(
        "#include <common>",
        "#include <common>\nattribute float aLen; attribute float aSpeed; varying vec2 vBUv; varying float vLen; varying float vSpeed;",
      )
      .replace("#include <uv_vertex>", "#include <uv_vertex>\nvBUv = uv; vLen = aLen; vSpeed = aSpeed;");
    sh.fragmentShader = sh.fragmentShader
      .replace(
        "#include <common>",
        "#include <common>\nuniform float uTime; varying vec2 vBUv; varying float vLen; varying float vSpeed;",
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         float bx = vBUv.x * vLen * 7.0;
         float bw = fwidth(bx);                                   // soft edges: hard ones shimmer as the belt runs
         float bf = fract(bx - uTime * vSpeed * 7.0);
         float mark = smoothstep(0.86 - bw, 0.86 + bw, bf) * (1.0 - smoothstep(1.0 - bw, 1.0, bf));
         diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.55, 0.52, 0.47), mark * 0.8);`,
      );
  };
  m.customProgramCacheKey = () => "dk-belt";
  return m;
}

interface Props {
  machines: Machine[];
  factories: Factory[];
  pos: Record<string, THREE.Vector3>;
  rpm: Record<string, number>;
  hover: string | null;
  selected: string | null;
  reduced: boolean;
  roofs: boolean;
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
  roofs,
  onHover,
  onPick,
  onInspect,
}: Props) {
  const meshes = useRef<Partial<Record<Geo, THREE.InstancedMesh | null>>>({});
  const discs = useRef<THREE.InstancedMesh>(null);
  const hubs = useRef<THREE.InstancedMesh>(null);
  const rings = useRef<THREE.InstancedMesh>(null);
  const spokes = useRef<THREE.InstancedMesh>(null);
  const belts = useRef<THREE.InstancedMesh>(null);
  const hit = useRef<THREE.InstancedMesh>(null);
  const live = useRef<number[]>([]);
  const born = useRef<number | null>(null);
  const settled = useRef(false);

  const fIndex = useMemo(() => Object.fromEntries(factories.map((f, i) => [f.id, i])), [factories]);
  const shapeKey = machines.map((m) => m.id + m.shape).join() + factories.map((f) => f.id).join();
  const insts = useKeyed(shapeKey, () => {
    const by = Object.fromEntries(GEO_KEYS.map((g) => [g, [] as Inst[]])) as Record<Geo, Inst[]>;
    factories.forEach((_, fi) => shedParts(fi, factories.length).forEach((p) => by.box.push(p)));
    machines.forEach((m, mi) => {
      const base = pos[m.id];
      if (!base) return;
      const fi = fIndex[m.factory] ?? 0;
      SHAPES[m.shape].parts.forEach((part, k) => {
        const paint = part.c === "accent" ? ACCENT[m.shape] : PAINT[part.c as Exclude<Paint, "accent">];
        const heat = (ANATOMY[m.shape].parts[k] ?? "").startsWith("bearing") || undefined;
        by[part.g].push({ mi, fi, part, base, color: new THREE.Color(paint), surf: SURFACE[part.c], heat });
      });
      // bearing housings the floor does not otherwise draw (bare motors on a loom or a mill)
      ANATOMY[m.shape].extra.forEach((x) => {
        if (x.id.startsWith("bearing"))
          by[x.part.g].push({
            mi,
            fi,
            part: x.part,
            base,
            color: new THREE.Color(PAINT.dark),
            surf: SURFACE.dark,
            heat: true,
          });
      });
    });
    return by;
  });
  const spinners0 = useKeyed(shapeKey, () =>
    machines.flatMap((m, mi) =>
      pos[m.id]
        ? SHAPES[m.shape].spin.map((s) => ({ mi, fi: fIndex[m.factory] ?? 0, s, base: pos[m.id], m }))
        : [],
    ),
  );
  // pulleys draw as V-groove sheaves, fans and impellers as a hub with blades; belted pulleys carry a ring
  const spinners = spinners0;
  const sheaveIdx = useKeyed(shapeKey, () => spinners.flatMap((it, i) => (it.s.blades ? [] : [i])));
  const hubIdx = useKeyed(shapeKey, () => spinners.flatMap((it, i) => (it.s.blades ? [i] : [])));
  const ringIdx = useKeyed(shapeKey, () =>
    spinners.flatMap((it, i) =>
      SHAPES[it.m.shape].belts.some(
        ([a, b]) => SHAPES[it.m.shape].spin[a] === it.s || SHAPES[it.m.shape].spin[b] === it.s,
      )
        ? [i]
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
  const beltTime = useMemo(() => ({ value: 0 }), []);
  const beltMat = useMemo(() => beltMaterial(beltTime), [beltTime]);
  // per-instance roughness, metalness and heat (aSurf) for every part geometry
  const surfAttr = useMemo(
    () =>
      Object.fromEntries(
        GEO_KEYS.map((g) => [
          g,
          new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, insts[g].length) * 3), 3),
        ]),
      ) as Record<Geo, THREE.InstancedBufferAttribute>,
    [insts],
  );
  const geos = useMemo(
    () =>
      Object.fromEntries(
        GEO_KEYS.map((g) => {
          const geo = GEOS[g].clone();
          geo.setAttribute("aSurf", surfAttr[g]);
          return [g, geo];
        }),
      ) as Record<Geo, THREE.BufferGeometry>,
    [surfAttr],
  );
  useEffect(() => () => GEO_KEYS.forEach((g) => geos[g].dispose()), [geos]);

  // colours: hovered / selected machine a touch lighter
  useLayoutEffect(() => {
    const lift = new THREE.Color("#ffffff");
    GEO_KEYS.forEach((g) => {
      const mesh = meshes.current[g];
      if (!mesh) return;
      const sa = surfAttr[g];
      insts[g].forEach((it, i) => {
        const id = it.mi >= 0 ? machines[it.mi].id : null;
        const c = it.color.clone();
        if (id && (id === hover || id === selected)) c.lerp(lift, 0.14);
        mesh.setColorAt(i, c);
        sa.setXYZ(i, it.surf[0], it.surf[1], 0);
      });
      sa.needsUpdate = true;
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
  }, [insts, hover, selected, machines, pos, surfAttr, roofs]);

  // the estate's meshes hide labels that sit behind them
  useEffect(() => {
    const list = GEO_KEYS.map((g) => meshes.current[g]).filter(
      (m): m is THREE.InstancedMesh => m != null && insts[m.userData.geo as Geo]?.length > 0,
    );
    list.forEach((m) => occluders.add(m));
    return () => list.forEach((m) => occluders.delete(m));
  }, [insts]);

  const off = useMemo(() => new THREE.Vector3(), []);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const angle = useRef<number[]>([]);
  const speed = useRef<number[]>([]); // 0 stopped .. 1 running, eased
  const stroke = useRef<number[]>([]); // phase of each machine's back-and-forth parts (loom shuttle, heddles)
  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    if (born.current === null) born.current = t;
    const t0 = born.current;
    const rise = (fi: number) =>
      reduced ? 0 : -RISE_DEPTH * (1 - easeOut((t - t0 - fi * STAGGER_S) / RISE_S));
    const entering = !reduced && t - t0 < RISE_S + STAGGER_S * factories.length + 0.1;
    const coast = 1 - Math.exp(-dt * 1.4); // a motor spins down (and up) over about two seconds
    const calm = 1 - Math.exp(-dt * 1.5); // the shake follows the score over ~2 s, so it never stutters
    const amp = machines.map((m, i) => {
      const run = isRunning(m) ? 1 : 0;
      speed.current[i] = (speed.current[i] ?? run) + (run - (speed.current[i] ?? run)) * coast;
      const target = store.frame[m.id]?.risk ?? 0; // live only: a stopped or silent machine has no frame
      live.current[i] = (live.current[i] ?? 0) + (target - (live.current[i] ?? 0)) * calm; // slow: no jitter
      // still when healthy (a fine hum read as shimmer), a visible shake as the 1 s score passes ~0.75 of its alarm level, and a
      // hard rattle past it (the amplitude is exaggerated to read on screen; the score is real)
      const over = Math.max(0, live.current[i] - 0.75);
      const a = 0.035 * Math.min(1, over * 2) + 0.04 * Math.min(1, Math.max(0, live.current[i] - 1));
      const w = ((rpm[m.type] ?? 0) / 60) * 2 * Math.PI * VIS_SPEED * 1.6 * speed.current[i];
      stroke.current[i] = ((stroke.current[i] ?? i) + (reduced ? 0 : w * dt)) % (Math.PI * 200);
      return reduced ? 0 : a * speed.current[i];
    });
    const heatOf = (mi: number) => {
      if (mi < 0) return 0;
      const r = live.current[mi] ?? 0;
      const m = machines[mi];
      const alarm = m.status === "alarm" || m.status === "early_match";
      const base = Math.min(1.6, Math.max(0, r - 0.9) * 3) + (alarm ? 0.5 : 0);
      return reduced ? base : base * (0.3 + 0.7 * speed.current[mi]); // steady heat glow: no blinking
    };
    const shake = (mi: number, fi: number) => {
      const a = amp[mi];
      const s = mi * 7.13;
      return off.set(
        a * Math.sin(t * 47 + s) * Math.sin(t * 3.1 + s),
        rise(fi) + a * 0.4 * Math.sin(t * 59 + s * 2),
        a * Math.sin(t * 53 + s * 3),
      );
    };
    GEO_KEYS.forEach((g) => {
      const mesh = meshes.current[g];
      if (!mesh) return;
      const sa = surfAttr[g];
      let hot = false;
      insts[g].forEach((it, i) => {
        if (it.heat) {
          sa.setZ(i, heatOf(it.mi));
          hot = true;
        }
        if (it.mi < 0) {
          if (settled.current && !entering) return; // sheds only move during the entrance
          off.set(0, rise(it.fi) - (it.roof && !roofs ? 50 : 0), 0); // roofs drop out of sight when zoomed in
        } else {
          shake(it.mi, it.fi);
          const o = it.part.o;
          if (o) off[o.axis] += o.amp * Math.sin(stroke.current[it.mi] * (o.hz ?? 1) + (o.ph ?? 0));
        }
        mesh.setMatrixAt(i, partMatrix(it.base, it.part, off, tmp));
      });
      mesh.instanceMatrix.needsUpdate = true;
      if (hot) sa.needsUpdate = true;
      if (!entering && !settled.current) mesh.computeBoundingSphere();
    });
    if (!entering) settled.current = true;

    const d = discs.current,
      hb = hubs.current,
      rg = rings.current,
      sp = spokes.current;
    if (d && sp && hb && rg) {
      spinners.forEach((it, i) => {
        const w = ((rpm[it.m.type] ?? 0) / 60) * 2 * Math.PI * VIS_SPEED * it.s.ratio * speed.current[it.mi];
        angle.current[i] = ((angle.current[i] ?? 0) + (reduced ? 0 : w * dt)) % (Math.PI * 2);
      });
      sheaveIdx.forEach((i, j) => {
        const it = spinners[i];
        d.setMatrixAt(j, discMatrix(it.base, it.s, angle.current[i], shake(it.mi, it.fi), tmp));
      });
      hubIdx.forEach((i, j) => {
        const it = spinners[i];
        hb.setMatrixAt(j, discMatrix(it.base, it.s, angle.current[i], shake(it.mi, it.fi), tmp));
      });
      ringIdx.forEach((i, j) => {
        const it = spinners[i];
        rg.setMatrixAt(j, ringMatrix(it.base, it.s, shake(it.mi, it.fi), tmp));
      });
      hb.count = hubIdx.length;
      rg.count = ringIdx.length;
      hb.instanceMatrix.needsUpdate = rg.instanceMatrix.needsUpdate = true;
      bladeList.forEach(({ si, k }, j) => {
        const it = spinners[si];
        sp.setMatrixAt(j, bladeMatrix(it.base, it.s, angle.current[si], k, shake(it.mi, it.fi), tmp));
      });
      d.count = sheaveIdx.length;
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
          b.setMatrixAt(i * 2 + j, mtx);
          lenA.setX(i * 2 + j, scale.setFromMatrixScale(mtx).x);
          spdA.setX(i * 2 + j, reduced ? 0 : (j ? -1 : 1) * surface);
        });
      });
      b.count = beltList.length * 2;
      b.instanceMatrix.needsUpdate = true;
      lenA.needsUpdate = spdA.needsUpdate = true;
      beltTime.value = t;
    }
  });

  const mat = useMemo(() => machineMaterial(true), []);
  const steel = useMemo(
    () => machineMaterial(false, { color: "#B9BDC2", roughness: 0.28, metalness: 1 }),
    [],
  );
  const spokeMat = useMemo(
    () => machineMaterial(false, { color: "#4A4744", roughness: 0.45, metalness: 0.7 }),
    [],
  );
  const rubber = useMemo(
    () => machineMaterial(false, { color: "#1b1a19", roughness: 0.8, metalness: 0 }),
    [],
  );
  return (
    <group>
      {GEO_KEYS.map((g) => (
        <instancedMesh
          key={`${g}-${insts[g].length}`}
          ref={(m) => {
            meshes.current[g] = m;
          }}
          userData={{ geo: g }}
          args={[geos[g], mat, Math.max(1, insts[g].length)]}
          count={insts[g].length}
          castShadow
          receiveShadow
          frustumCulled={false}
        />
      ))}
      <instancedMesh
        ref={discs}
        args={[GEOS.sheave, steel, Math.max(1, sheaveIdx.length)]}
        castShadow
        receiveShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={hubs}
        args={[HUB_GEO, spokeMat, Math.max(1, hubIdx.length)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={rings}
        args={[RING_GEO, rubber, Math.max(1, ringIdx.length)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={spokes}
        args={[BLADE_GEO, spokeMat, Math.max(1, bladeList.length)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={belts}
        args={[beltGeo, beltMat, Math.max(1, beltList.length * 2)]}
        castShadow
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
      const parts = SHAPES[m.shape].parts.map((p) => {
        const g = GEOS[p.g].index ? GEOS[p.g].toNonIndexed() : GEOS[p.g].clone();
        for (const k of Object.keys(g.attributes))
          if (k !== "position" && k !== "normal") g.deleteAttribute(k);
        return g.applyMatrix4(partMatrix(zero, p, zero));
      });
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
