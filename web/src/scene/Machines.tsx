// The estate's sheds and machines. Every piece (a casting, a pulley, a warp yarn, a roof beam) is an instance in
// one mesh per kind of geometry, placed once; its motion is worked out in the vertex shader from a few numbers
// per machine (scene/rig.ts). Machines shake with the live anomaly score of the 1 s window under the play
// cursor; pulleys, fans, gears, shuttles and belts move at the machine type's ASSUMED nameplate speed
// (meta.nominal_rpm), scaled down to read on screen. A machine the backend reports as STOPPED spins down and
// stays still; a lost sensor keeps its last known state (the label says so).
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@react-three/fiber";
import { Select } from "@react-three/postprocessing";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { store, type Factory, type Machine, type Shape } from "../api";
import { isRunning } from "../theme";
import { ANATOMY } from "../machine/anatomy";
import { floorMaterial, GEO, machineMaterial, surfaceOf } from "./geo";
import { useKeyed } from "./fx";
import { solids } from "./labels";
import {
  ACCENT,
  MARK,
  PAINT,
  SHAPES,
  SHED,
  allParts,
  beltLoop,
  partMatrix,
  shedCenter,
  type Geo,
  type Paint,
  type Part,
} from "./layout";
import {
  MAX_DT,
  VIS_SPEED,
  WRAP,
  disposeMesh,
  rigMesh,
  rigPars,
  rigged,
  slots,
  type Item,
  type Motion,
  type Rig,
} from "./rig";

const RISE_S = 0.5,
  STAGGER_S = 0.12,
  RISE_DEPTH = 3;
const easeOut = (t: number) => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);
const ROOF: Motion = { k: "roof" };

const SHED_COLORS = { floor: "#2B2A28", wall: "#3B3A37", post: "#4A4844", truss: "#57544F" };
type V = [number, number, number];

/** The shed around the machines: frame, walls, crane, and what stands along the walls. Scenery, no data. */
function shedItems(fi: number, n: number, slot: number, fine: boolean): [Geo, Item][] {
  const c = shedCenter(fi, n);
  const { w, d, wall, roof } = SHED;
  const out: [Geo, Item][] = [];
  const steel: [number, number] = [0.55, 0.5];
  let mo: Motion | undefined; // overhead steel and the front posts fold away when the camera goes inside a shed
  const add = (g: Geo, p: V, s: V, col: string, r?: V, surf = steel) =>
    out.push([g, { m: partMatrix(c, { p, s, r }), color: new THREE.Color(col), surf, slot, mo }]);
  const box = (p: V, s: V, col: string, r?: V) => add("box", p, s, col, r);
  const H = Math.PI / 2;
  // walls: profiled sheet between the posts, with a kerb under and a capping on top
  const sheets: [number, number, number, number][] = [
    [0, -d / 2, w, 0],
    [-w / 2, 0, d, H],
    [w / 2, 0, d, -H],
    [-w * 0.33, d / 2, w * 0.34, Math.PI], // front, with the door gap
    [w * 0.33, d / 2, w * 0.34, Math.PI],
  ];
  for (const [x, z, len, turn] of sheets) {
    add("sheet", [x, 0.12 + wall / 2, z], [len, wall, 0.1], SHED_COLORS.wall, [0, turn, 0]);
    box([x, 0.12 + wall + 0.015, z], [len, 0.03, 0.14], SHED_COLORS.post, [0, turn, 0]);
    box([x, 0.15, z], [len, 0.07, 0.16], "#2F2D2A", [0, turn, 0]);
  }
  for (const x of [-w / 2, 0, w / 2])
    for (const z of [-d / 2, d / 2]) {
      mo = z > 0 ? ROOF : undefined; // the front posts would stand between the camera and a machine
      add("ibeam", [x, roof / 2, z], [0.13, roof, 0.15], SHED_COLORS.post);
      box([x, 0.135, z], [0.26, 0.03, 0.26], SHED_COLORS.post); // base plate
      if (fine)
        for (const sx of [-0.1, 0.1])
          for (const sz of [-0.1, 0.1]) add("hex", [x + sx, 0.16, z + sz], [0.035, 0.03, 0.035], "#8A8780");
    }
  const rise = 0.7,
    half = d / 2,
    len = Math.hypot(half, rise),
    tilt = Math.atan2(rise, half);
  mo = ROOF;
  for (const z of [-d / 2, d / 2]) box([0, roof, z], [w + 0.1, 0.1, 0.1], SHED_COLORS.truss); // eaves
  box([0, roof + rise, 0], [w + 0.1, 0.1, 0.1], SHED_COLORS.truss); // ridge
  for (const x of [-w / 2, 0, w / 2]) {
    box([x, roof + rise / 2, -half / 2], [0.08, 0.08, len], SHED_COLORS.truss, [tilt, 0, 0]);
    box([x, roof + rise / 2, half / 2], [0.08, 0.08, len], SHED_COLORS.truss, [-tilt, 0, 0]);
    box([x, roof + rise / 2, 0], [0.05, rise, 0.05], SHED_COLORS.truss); // king post
  }
  // crane runway beams on the long walls, a crane bridge with its hoist, and a cable tray
  const rail = roof - 0.32;
  for (const z of [-d / 2 + 0.12, d / 2 - 0.12]) {
    box([0, rail, z], [w - 0.1, 0.14, 0.1], SHED_COLORS.truss);
    box([0, rail + 0.08, z], [w - 0.1, 0.02, 0.16], SHED_COLORS.truss);
  }
  const cx = w / 2 - 0.35; // crane parked at the end of the bay, out of the line of sight
  box([cx, rail + 0.13, 0], [0.12, 0.12, d - 0.2], "#5A4E2C"); // crane bridge (muted yellow)
  box([cx, rail - 0.02, 0.2], [0.22, 0.14, 0.2], "#524E49"); // hoist
  box([cx, rail - 0.45, 0.2], [0.012, 0.7, 0.012], "#2E2B28"); // hoist rope
  box([cx, rail - 0.82, 0.2], [0.08, 0.06, 0.05], "#524E49"); // hook block
  box([0, roof - 0.62, -d / 2 + 0.12], [w - 0.4, 0.04, 0.22], "#433F3A"); // cable tray
  mo = undefined;
  // along the side walls: electrical panel, oil drums, a fire extinguisher
  box([-w / 2 + 0.13, 0.62, -0.2], [0.1, 0.7, 0.42], "#403D39");
  box([-w / 2 + 0.185, 0.62, -0.2], [0.01, 0.62, 0.36], "#504C47");
  box([-w / 2 + 0.195, 0.8, -0.2], [0.012, 0.08, 0.24], "#292623");
  if (fine) {
    for (const z of [-0.3, -0.2, -0.1])
      add("hex", [-w / 2 + 0.2, 0.62, z], [0.035, 0.02, 0.035], "#8A8780", [0, 0, H]);
    for (const [x, z, col] of [
      [w / 2 - 0.3, 1.75, "#5B3A24"],
      [w / 2 - 0.62, 1.92, "#3F4A3E"],
    ] as const) {
      add("cyl", [x, 0.37, z], [0.3, 0.5, 0.3], col); // oil drums
      for (const y of [0.13, 0.29, 0.45, 0.61]) add("cyl", [x, y, z], [0.316, 0.018, 0.316], col);
    }
    add("cyl", [-w / 2 + 0.17, 0.37, 0.42], [0.09, 0.3, 0.09], "#8E1F14", undefined, [0.35, 0.1]); // extinguisher
    add("dome", [-w / 2 + 0.17, 0.54, 0.42], [0.09, 0.05, 0.09], "#8E1F14", undefined, [0.35, 0.1]);
    box([-w / 2 + 0.17, 0.58, 0.42], [0.03, 0.05, 0.06], "#1F1E1D");
  }
  return out;
}

/** Put a belt where its machine is: shaken with it, and fluttering on its slack run once the machine runs rough. */
const beltPose = (rig: Rig) => ({
  pars: `#include <common>
${rigPars(rig.size)}
attribute float aSlot; attribute vec2 aLoop; attribute vec3 aOut; varying float vMark;`,
  begin: `#include <begin_vertex>
int bs = int(aSlot + 0.5);
transformed += uRigPos[bs].xyz + aOut * uRigSig[bs].z * aLoop.y * sin(uRigTime * 21.0 + aLoop.x * 1.6);
vMark = aLoop.x - uRigRun[bs].w;`,
});
/** A rubber V-belt, lit like everything else, with printed marks that travel at the belt's speed. */
function beltMaterial(rig: Rig) {
  const pose = beltPose(rig);
  const m = new THREE.MeshStandardMaterial({ color: "#1b1a19", roughness: 0.78, metalness: 0 });
  m.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, rig.uniforms);
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", pose.pars)
      .replace("#include <begin_vertex>", pose.begin);
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vMark;")
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         float bw = fwidth(vMark);                                // soft edges: hard ones shimmer as the belt runs
         float bf = abs(fract(vMark) - 0.5);
         float mark = 1.0 - smoothstep(0.08 - bw, 0.08 + bw, bf);
         diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.55, 0.52, 0.47), mark * 0.8);`,
      );
  };
  m.customProgramCacheKey = () => `dk-belt${rig.size}`;
  return m;
}
function beltDepth(rig: Rig) {
  const pose = beltPose(rig);
  const m = new THREE.MeshDepthMaterial();
  m.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, rig.uniforms);
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", pose.pars)
      .replace("#include <begin_vertex>", pose.begin);
  };
  m.customProgramCacheKey = () => `dk-belt-depth${rig.size}`;
  return m;
}

const colourOf = (shape: Shape, c: Paint) =>
  new THREE.Color(c === "accent" ? ACCENT[shape] : PAINT[c as Exclude<Paint, "accent">]);

/** Pieces too small to matter for a machine's outline or for what it hides. */
const minor = (p: Part) => p.fine || p.mo?.k === "vane" || p.g === "guard" || p.g === "yarns";

/** A machine standing at the origin as one plain geometry, for the alert outline. Built once per shape. */
const outlines = new Map<Shape, THREE.BufferGeometry>();
function outlineOf(shape: Shape): THREE.BufferGeometry {
  let g = outlines.get(shape);
  if (!g) {
    const zero = new THREE.Vector3();
    g = mergeGeometries(
      allParts(shape)
        .filter((p) => !minor(p))
        .map((p) => {
          const q = GEO[p.g].index ? GEO[p.g].toNonIndexed() : GEO[p.g].clone();
          for (const k of Object.keys(q.attributes))
            if (k !== "position" && k !== "normal") q.deleteAttribute(k);
          return q.applyMatrix4(partMatrix(zero, p));
        }),
      false,
    );
    outlines.set(shape, g);
  }
  return g;
}

interface Props {
  machines: Machine[];
  factories: Factory[];
  pos: Record<string, THREE.Vector3>;
  rpm: Record<string, number>;
  rig: Rig;
  hover: string | null;
  selected: string | null;
  reduced: boolean;
  roofs: boolean;
  /** phones: leave out the smallest pieces and all shadows */
  lite: boolean;
  onHover: (id: string | null) => void;
  onPick: (id: string) => void;
  onInspect: (id: string) => void;
}

export function Machines({
  machines,
  factories,
  pos,
  rpm,
  rig,
  hover,
  selected,
  reduced,
  roofs,
  lite,
  onHover,
  onPick,
  onInspect,
}: Props) {
  const nM = machines.length,
    nF = factories.length;
  const at = useMemo(() => slots(nM, nF), [nM, nF]);
  const shapeKey = `${lite}|${rig.size}|${machines.map((m) => m.id + m.shape).join()}|${factories.map((f) => f.id).join()}`;

  const built = useKeyed(shapeKey, () => {
    const by = new Map<Geo, Item[]>();
    const push = (g: Geo, it: Item) => {
      const l = by.get(g);
      if (l) l.push(it);
      else by.set(g, [it]);
    };
    factories.forEach((_, fi) => shedItems(fi, nF, at.shed(fi), !lite).forEach(([g, it]) => push(g, it)));
    const belts: THREE.BufferGeometry[] = [];
    machines.forEach((m, mi) => {
      const base = pos[m.id];
      if (!base) return;
      const def = SHAPES[m.shape],
        ana = ANATOMY[m.shape];
      const put = (part: Part, heat = false) => {
        if (lite && part.fine) return;
        push(part.g, {
          m: partMatrix(base, part),
          color: colourOf(m.shape, part.c),
          surf: surfaceOf(part.c, !!part.mo),
          slot: at.machine(mi),
          base,
          mo: part.mo,
          heat,
        });
      };
      allParts(m.shape).forEach((part, k) => put(part, (ana.parts[k] ?? "").startsWith("bearing")));
      // bearing housings the floor does not otherwise draw (bare motors on a loom or a mill)
      ana.extra.forEach((x) => x.id.startsWith("bearing") && put({ ...x.part, c: "dark" }, true));
      def.belts.forEach(([a, b]) => {
        const g = beltLoop(def.spin[a], def.spin[b]).translate(base.x, base.y, base.z);
        const n = g.attributes.position.count;
        g.setAttribute(
          "aSlot",
          new THREE.Float32BufferAttribute(new Float32Array(n).fill(at.machine(mi)), 1),
        );
        belts.push(g);
      });
    });

    const mat = rigged(machineMaterial(true), rig);
    const depth = lite ? null : rigged(new THREE.MeshDepthMaterial(), rig);
    const meshes = [...by].map(([g, items]) =>
      // bolts and wire are too thin to throw a shadow anyone would see
      rigMesh(GEO[g], items, mat, g === "hex" || g === "guard" ? null : depth),
    );
    // the shed floors: one slab each, with joints, pads and walkway lines painted by the shader
    const slab = new THREE.InstancedMesh(GEO.box, floorMaterial(), nF);
    factories.forEach((_, fi) => {
      const c = shedCenter(fi, nF);
      slab.setMatrixAt(fi, partMatrix(c, { p: [0, 0.06, 0], s: [SHED.w, 0.12, SHED.d] }));
    });
    slab.receiveShadow = true;
    slab.computeBoundingSphere();
    let belt: THREE.Mesh | null = null;
    if (belts.length) {
      belt = new THREE.Mesh(mergeGeometries(belts, false), beltMaterial(rig));
      belts.forEach((g) => g.dispose());
      belt.castShadow = !lite;
      belt.frustumCulled = false;
      belt.customDepthMaterial = beltDepth(rig);
    }
    // what can hide a label: the walls and the machines' own bulk (not beams, pipes or bolts)
    const hide: THREE.Box3[] = [];
    const unit = new THREE.Box3(new THREE.Vector3(-0.5, -0.5, -0.5), new THREE.Vector3(0.5, 0.5, 0.5));
    by.get("sheet")?.forEach((it) => hide.push(unit.clone().applyMatrix4(it.m)));
    machines.forEach((m) => {
      if (!pos[m.id]) return;
      const b = new THREE.Box3();
      allParts(m.shape).forEach((p) => {
        if (!minor(p) && Math.min(...p.s) > 0.12)
          b.union(unit.clone().applyMatrix4(partMatrix(pos[m.id], p)));
      });
      hide.push(b);
    });
    return { meshes, slab, belt, hide };
  });
  useEffect(() => {
    solids.set(built, built.hide);
    return () => {
      solids.delete(built);
      built.meshes.forEach(disposeMesh);
      disposeMesh(built.slab);
      built.belt?.geometry.dispose();
    };
  }, [built]);

  // an invisible box round each machine takes the mouse
  const hit = useRef<THREE.InstancedMesh>(null);
  useLayoutEffect(() => {
    const h = hit.current;
    if (!h) return;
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shapeKey, pos]);

  const outline = useRef<(THREE.Mesh | null)[]>([]);
  const born = useRef<number | null>(null);
  const factoryOf = useMemo(
    () =>
      machines.map((m) =>
        Math.max(
          0,
          factories.findIndex((f) => f.id === m.factory),
        ),
      ),
    [machines, factories],
  );
  useFrame(({ clock }, raw) => {
    const dt = Math.min(raw, MAX_DT);
    const t = clock.elapsedTime;
    born.current ??= t;
    const t0 = born.current;
    if (t - t0 > nF * STAGGER_S + RISE_S) rig.entered = true;
    const rise = (fi: number) =>
      reduced || rig.entered ? 0 : -RISE_DEPTH * (1 - easeOut((t - t0 - fi * STAGGER_S) / RISE_S));
    const coast = 1 - Math.exp(-dt * 1.4); // a motor spins down (and up) over about two seconds
    const calm = 1 - Math.exp(-dt * 1.5); // the shake follows the score over ~2 s, so it never stutters
    const near = 1 - Math.exp(-dt * 12);
    const { pos: P, run: R, sig: S } = rig;
    for (let i = 0; i < nM; i++) {
      const m = machines[i];
      const k = at.machine(i) * 4;
      const on = isRunning(m) ? 1 : 0;
      const fresh = R[k + 1] === 0; // first frame: start where the machine already is
      if (fresh) R[k + 1] = i + 0.01; // each machine at its own point of the stroke
      R[k + 2] = fresh ? on : R[k + 2] + (on - R[k + 2]) * coast;
      const v = R[k + 2];
      // live only: a stopped or silent machine has no frame
      const score = S[k] + ((store.frame[m.id]?.risk ?? 0) - S[k]) * calm;
      S[k] = score;
      const w = reduced ? 0 : ((rpm[m.type] ?? 0) / 60) * 2 * Math.PI * VIS_SPEED * v;
      const belt = SHAPES[m.shape].belts[0];
      const pulley = belt ? SHAPES[m.shape].spin[belt[0]].radius * 0.84 : 0;
      rig.turn(at.machine(i), dt, w, w * 1.6, (-w * pulley) / MARK); // the belt runs with its pulleys
      // still when healthy (a fine hum read as shimmer), a visible shake as the 1 s score passes ~0.75 of its
      // alarm level, and a hard rattle past it (exaggerated to read on screen; the score is real)
      const over = Math.max(0, score - 0.75);
      const a = reduced
        ? 0
        : (0.035 * Math.min(1, over * 2) + 0.04 * Math.min(1, Math.max(0, score - 1))) * v;
      const s = i * 7.13;
      P[k] = a * Math.sin(t * 47 + s) * Math.sin(t * 3.1 + s);
      P[k + 1] = rise(factoryOf[i]) + a * 0.4 * Math.sin(t * 59 + s * 2);
      P[k + 2] = a * Math.sin(t * 53 + s * 3);
      const alarm = m.status === "alarm" || m.status === "early_match";
      const heat = Math.min(1.6, Math.max(0, score - 0.9) * 3) + (alarm ? 0.5 : 0);
      P[k + 3] = reduced ? heat : heat * (0.3 + 0.7 * v); // steady heat glow: no blinking
      S[k + 1] = a;
      S[k + 2] = a * 0.35;
      const lit = m.id === hover || m.id === selected ? 1 : 0;
      S[k + 3] += (lit - S[k + 3]) * near;
      const st = at.station(i) * 4;
      S[st] = Math.min(1.4, score);
      const o = outline.current[i];
      const p = pos[m.id];
      if (o && p) o.position.set(p.x + P[k], p.y + P[k + 1], p.z + P[k + 2]);
    }
    for (let f = 0; f < nF; f++) {
      const k = at.shed(f) * 4;
      P[k + 1] = rise(f);
      R[k + 2] = 1; // the yard's own plant (compressor fan) always runs
      if (!reduced) rig.turn(at.shed(f), dt, 3, 3);
    }
    rig.time.value = reduced ? 0 : t % WRAP;
    const roof = roofs ? 1 : 0;
    const left = roof - rig.roof.value;
    rig.roof.value =
      reduced || Math.abs(left) < 0.004 ? roof : rig.roof.value + left * (1 - Math.exp(-dt * 9));
  });

  return (
    <group>
      {built.meshes.map((m) => (
        <primitive key={m.uuid} object={m} dispose={null} />
      ))}
      <primitive object={built.slab} dispose={null} />
      {built.belt && <primitive object={built.belt} dispose={null} />}
      <instancedMesh
        ref={hit}
        args={[GEO.box, undefined, Math.max(1, nM)]}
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
      {!lite && <OutlineProxies machines={machines} pos={pos} refs={outline} />}
    </group>
  );
}

const PROXY = new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false });
const NOTHING = new THREE.BufferGeometry().setAttribute(
  "position",
  new THREE.Float32BufferAttribute(new Float32Array(9), 3),
);

/** One plain copy of each alerting machine, never drawn itself, so the outline effect can trace it. */
function OutlineProxies({
  machines,
  pos,
  refs,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  refs: React.RefObject<(THREE.Mesh | null)[]>;
}) {
  // prepare the outlines and their shaders while the page loads, not at the moment of the first alert
  const [warm, setWarm] = useState(true);
  useEffect(() => {
    machines.forEach((m) => outlineOf(m.shape));
    const id = setTimeout(() => setWarm(false), 2500);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <Select enabled>
      {warm && <mesh geometry={NOTHING} material={PROXY} dispose={null} />}
      {machines.map((m, i) =>
        (m.status === "alarm" || m.status === "early_match") && pos[m.id] ? (
          <mesh
            key={m.id}
            ref={(o) => {
              refs.current[i] = o;
            }}
            geometry={outlineOf(m.shape)}
            material={PROXY}
            position={pos[m.id].toArray()}
            dispose={null}
          />
        ) : null,
      )}
    </Select>
  );
}
