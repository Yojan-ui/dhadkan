// The plant around the machines: utilities (transformer, distribution panel, compressor, water tank, grain
// intake, dispatch), the cables, pipes and product lanes that link them (from /api/plant, a SIMULATED
// layout), and high-bay lamps over each shed. A link shows its dashes while whatever feeds it is running (a
// machine the backend reports running, or a utility, which is always on); a stopped pump's pipe goes plain.
// With Connections on, the focused machine's links light up, the rest dim, and the links its stop would
// travel (the cascade) turn signal orange. Utilities carry no sensor: they never get a status ring.
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Cascade, Factory, Machine, Plant as PlantData } from "../api";
import { C, isRunning } from "../theme";
import { SHED, partMatrix, shedCenter, type Geo } from "./layout";
import { GEO, machineMaterial } from "./geo";
import { useKeyed } from "./fx";
import { solids } from "./labels";
import { MAX_DT, disposeMesh, rigMesh, rigged, slots, type Item, type Rig } from "./rig";
import { KIND_COLOUR, SACKS, UTIL_AT, UTIL_PARTS, plantRuns, segMatrix, type Run } from "./plantLayout";

const SEG_GEO = new THREE.CylinderGeometry(0.5, 0.5, 1, 14, 1, true);
const JOINT_GEO = new THREE.SphereGeometry(0.5, 12, 7); // a bend: closes the corner between two straight runs
const COLLAR_GEO = new THREE.CylinderGeometry(0.5, 0.5, 1, 18); // flanges and clamps along a pipe

/** Pipes, cables and product lanes: lit, painted pipe (its link colour), with the flow dashes glowing. */
function flowMaterial() {
  const m = new THREE.MeshStandardMaterial({ roughness: 0.45, metalness: 0.35, side: THREE.DoubleSide });
  m.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
         attribute float aLen; attribute float aSpeed; attribute vec3 aCol; attribute float aGlow;
         varying vec2 vFUv; varying float vLen; varying float vSpeed; varying vec3 vCol; varying float vGlow;`,
      )
      .replace(
        "#include <uv_vertex>",
        "#include <uv_vertex>\nvFUv = uv; vLen = aLen; vSpeed = aSpeed; vCol = aCol; vGlow = aGlow;",
      );
    sh.fragmentShader = sh.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec2 vFUv; varying float vLen; varying float vSpeed; varying vec3 vCol; varying float vGlow;`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         diffuseColor.rgb = vCol * 0.62;
         float fd = fract(vFUv.y * vLen * 2.6);   // still dashes: moving ones read as flicker
         float dash = smoothstep(0.0, 0.12, fd) * (1.0 - smoothstep(0.3, 0.42, fd)) * step(0.001, abs(vSpeed));`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        "#include <emissivemap_fragment>\ntotalEmissiveRadiance += vCol * dash * (0.18 + 1.1 * vGlow);",
      );
  };
  m.customProgramCacheKey = () => "dk-flow";
  return m;
}
const _up = new THREE.Vector3(0, 1, 0);
const _c = new THREE.Color();

interface Piece {
  ri: number;
  len: number;
  m: THREE.Matrix4;
}

interface Props {
  plant: PlantData;
  factories: Factory[];
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
  /** Connections on: dim what is not about the focused machine */
  show: boolean;
  rig: Rig;
  lite: boolean;
  focus: string | null;
  cascade: Cascade | null;
}

export function PlantMesh({
  plant,
  factories,
  machines,
  pos,
  reduced,
  show,
  rig,
  lite,
  focus,
  cascade,
}: Props) {
  const n = factories.length;
  // ---- utilities and lamps: one instanced mesh per geometry. The lamp fittings fold away with the roof (they
  // would hang in front of a close camera).
  const at = slots(machines.length, n);
  const built = useKeyed(
    `${lite}|${rig.size}|${factories.map((f) => f.id).join()}|${machines.length}`,
    () => {
      const by = new Map<Geo, Item[]>();
      const lamp: Item[] = [];
      const hide: THREE.Box3[] = [];
      const pools: THREE.Matrix4[] = [];
      factories.forEach((f, fi) => {
        const c = shedCenter(fi, n).setY(0);
        const slot = at.shed(fi);
        for (const u of plant.factories[f.id]?.utilities ?? []) {
          if (u === "db") continue; // drawn with the shed
          const parts = u === "dispatch" && f.id === "C" ? SACKS : (UTIL_PARTS[u] ?? []);
          const [ux, uz] = UTIL_AT[u] ?? [0, 0];
          const base = new THREE.Vector3(c.x + ux, 0, c.z + uz);
          for (const p of parts) {
            if (lite && p.fine) continue;
            const m = partMatrix(base, p);
            const it: Item = {
              m,
              color: new THREE.Color(p.col),
              surf: p.surf ?? [0.6, 0.35],
              slot,
              base,
              mo: p.mo,
            };
            const l = by.get(p.g);
            if (l) l.push(it);
            else by.set(p.g, [it]);
            if (Math.min(...p.s) > 0.2)
              hide.push(
                new THREE.Box3(
                  new THREE.Vector3(-0.5, -0.5, -0.5),
                  new THREE.Vector3(0.5, 0.5, 0.5),
                ).applyMatrix4(m),
              );
          }
        }
        // high-bay lamps: a reflector and a lit lens under the trusses, and a soft pool on the floor
        for (const x of [-SHED.w / 4, SHED.w / 4])
          for (const z of [-0.7, 1.1]) {
            const add = (g: Geo, y: number, s: [number, number, number], col: string, to: Item[] | null) => {
              const it: Item = {
                m: partMatrix(c, { p: [x, y, z], s }),
                color: new THREE.Color(col),
                surf: [0.45, 0.6],
                slot,
                mo: { k: "roof" },
              };
              if (to) to.push(it);
              else if (by.has(g)) by.get(g)?.push(it);
              else by.set(g, [it]);
            };
            add("cyl", SHED.roof - 0.25, [0.012, 0.28, 0.012], "#2E2B28", null);
            add("cone", SHED.roof - 0.41, [0.17, 0.12, 0.17], "#3E3C39", null);
            add("cyl", SHED.roof - 0.48, [0.3, 0.02, 0.3], "#FFE2B8", lamp);
            pools.push(
              new THREE.Matrix4().compose(
                new THREE.Vector3(c.x + x, 0.128, c.z + z),
                new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2),
                new THREE.Vector3(2.2, 2.2, 1),
              ),
            );
          }
      });
      const mat = rigged(machineMaterial(true), rig);
      const depth = lite ? null : rigged(new THREE.MeshDepthMaterial(), rig);
      const meshes = [...by].map(([g, items]) => rigMesh(GEO[g], items, mat, g === "hex" ? null : depth));
      const lens = rigMesh(
        GEO.cyl,
        lamp,
        rigged(new THREE.MeshBasicMaterial({ toneMapped: false }), rig),
        null,
      );
      lens.receiveShadow = false;
      return { meshes: [...meshes, lens], hide, pools };
    },
  );
  useEffect(() => {
    solids.set(built, built.hide);
    return () => {
      solids.delete(built);
      built.meshes.forEach(disposeMesh);
    };
  }, [built]);

  // ---- links
  const key = machines.map((m) => m.id).join() + Object.keys(pos).length;
  const runs: Run[] = useMemo(
    () => plantRuns(plant, factories, machines, pos),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [plant, factories, key],
  );
  // straight runs, the bends between them, and flanges where a pipe meets a machine: three meshes, one material
  const pieces = useMemo(() => {
    const seg: Piece[] = [],
      joint: Piece[] = [],
      collar: Piece[] = [];
    runs.forEach((r, ri) => {
      r.segs.forEach((s, k) => {
        const len = s.a.distanceTo(s.b);
        seg.push({ ri, len, m: segMatrix(s, new THREE.Matrix4()) });
        if (s.flat) return;
        const d = s.r * 2;
        if (k > 0)
          joint.push({
            ri,
            len: 0,
            m: new THREE.Matrix4().compose(
              s.a,
              new THREE.Quaternion(),
              new THREE.Vector3(d * 1.12, d * 1.12, d * 1.12),
            ),
          });
        if (lite || r.edge.kind === "power" || r.edge.kind === "standby") return;
        // a flange about every 1.1 m along a pipe
        const dir = s.b.clone().sub(s.a).normalize();
        const turn = new THREE.Quaternion().setFromUnitVectors(_up, dir);
        const n = Math.floor(len / 1.1);
        for (let j = 0; j < n; j++)
          collar.push({
            ri,
            len: 0,
            m: new THREE.Matrix4().compose(
              s.a.clone().lerp(s.b, (j + 0.5) / n),
              turn,
              new THREE.Vector3(d * 1.7, 0.035, d * 1.7),
            ),
          });
      });
    });
    return [seg, joint, collar];
  }, [runs, lite]);
  const geos = useMemo(
    () =>
      [SEG_GEO, JOINT_GEO, COLLAR_GEO].map((base, i) => {
        const g = base.clone();
        const k = Math.max(1, pieces[i].length);
        for (const [name, size] of [
          ["aLen", 1],
          ["aSpeed", 1],
          ["aCol", 3],
          ["aGlow", 1],
        ] as const)
          g.setAttribute(name, new THREE.InstancedBufferAttribute(new Float32Array(k * size), size));
        return g;
      }),
    [pieces],
  );
  useEffect(() => () => geos.forEach((g) => g.dispose()), [geos]);
  const mat = useMemo(() => flowMaterial(), []);
  const flow = useRef<(THREE.InstancedMesh | null)[]>([]);
  useLayoutEffect(() => {
    pieces.forEach((list, i) => {
      const mesh = flow.current[i];
      if (!mesh) return;
      const len = geos[i].getAttribute("aLen") as THREE.InstancedBufferAttribute;
      list.forEach((p, k) => {
        mesh.setMatrixAt(k, p.m);
        len.setX(k, p.len);
      });
      mesh.count = list.length;
      mesh.instanceMatrix.needsUpdate = true;
      len.needsUpdate = true;
    });
  }, [pieces, geos]);

  // per frame: speed (is the source running?), colour and glow (connections / cascade)
  const byId = useMemo(() => Object.fromEntries(machines.map((m) => [m.id, m])), [machines]);
  const hotEdges = useMemo(() => new Set((cascade?.via ?? []).map((e) => `${e.from}>${e.to}`)), [cascade]);
  const accent = useMemo(() => new THREE.Color(C.accent), []);
  const cols = useMemo(() => runs.map((r) => new THREE.Color(KIND_COLOUR[r.edge.kind])), [runs]);
  const target = useMemo(
    () =>
      runs.map((r) => {
        const e = r.edge;
        const mine = focus !== null && (e.from === focus || e.to === focus);
        if (hotEdges.has(`${e.from}>${e.to}`)) return 2; // orange
        if (!show) return e.kind === "material" ? (mine ? 0.3 : 0) : mine ? 1 : 0.35; // floor lanes stay quiet
        return mine ? 1 : focus ? 0.05 : 0.6;
      }),
    [runs, hotEdges, focus, show],
  );
  const glow = useRef<number[]>([]);
  const settled = useRef(false);
  useEffect(() => {
    settled.current = false; // something changed: ease to it, then stop writing until the next change
  }, [target, byId, geos, reduced]);
  useFrame((_, raw) => {
    if (settled.current) return;
    const k = 1 - Math.exp(-Math.min(raw, MAX_DT) * 6);
    let still = true;
    target.forEach((t, ri) => {
      const g = glow.current[ri] ?? t;
      const next = Math.abs(t - g) < 0.003 ? t : g + (t - g) * k;
      if (next !== t) still = false;
      glow.current[ri] = next;
    });
    pieces.forEach((list, i) => {
      const spd = geos[i].getAttribute("aSpeed") as THREE.InstancedBufferAttribute;
      const col = geos[i].getAttribute("aCol") as THREE.InstancedBufferAttribute;
      const gl = geos[i].getAttribute("aGlow") as THREE.InstancedBufferAttribute;
      list.forEach(({ ri }, j) => {
        const r = runs[ri];
        const src = byId[r.edge.from];
        const on = src ? isRunning(src) : r.edge.kind !== "standby"; // a standby pipe carries nothing until needed
        spd.setX(j, i > 0 || reduced || !on ? 0 : 1);
        const g = glow.current[ri];
        _c.copy(cols[ri]);
        if (g > 1) _c.lerp(accent, Math.min(1, g - 1));
        else _c.multiplyScalar(0.35 + 0.65 * Math.min(1, g));
        col.setXYZ(j, _c.r, _c.g, _c.b);
        gl.setX(j, Math.min(1, Math.max(0, g - 0.5)));
      });
      spd.needsUpdate = col.needsUpdate = gl.needsUpdate = true;
    });
    settled.current = still;
  });

  const pool = useMemo(() => {
    const cv = document.createElement("canvas");
    cv.width = cv.height = 128;
    const g = cv.getContext("2d");
    if (g) {
      const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
      gr.addColorStop(0, "rgba(255,214,160,0.55)");
      gr.addColorStop(0.5, "rgba(255,200,140,0.18)");
      gr.addColorStop(1, "rgba(255,200,140,0)");
      g.fillStyle = gr;
      g.fillRect(0, 0, 128, 128);
    }
    return new THREE.CanvasTexture(cv);
  }, []);

  const poolMesh = useRef<THREE.InstancedMesh>(null);
  useLayoutEffect(() => {
    const m = poolMesh.current;
    if (!m) return;
    built.pools.forEach((p, i) => m.setMatrixAt(i, p));
    m.instanceMatrix.needsUpdate = true;
  }, [built]);

  return (
    <group>
      {built.meshes.map((m) => (
        <primitive key={m.uuid} object={m} dispose={null} />
      ))}
      {geos.map((g, i) => (
        <instancedMesh
          key={g.uuid}
          ref={(m) => {
            flow.current[i] = m;
          }}
          args={[g, mat, Math.max(1, pieces[i].length)]}
          frustumCulled={false}
        />
      ))}
      <instancedMesh
        ref={poolMesh}
        args={[undefined, undefined, Math.max(1, built.pools.length)]}
        frustumCulled={false}
      >
        <planeGeometry />
        <meshBasicMaterial
          map={pool}
          transparent
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          opacity={0.5}
        />
      </instancedMesh>
    </group>
  );
}
