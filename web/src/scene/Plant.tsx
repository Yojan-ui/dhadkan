// The plant around the machines: utilities (transformer, distribution panel, compressor, water tank, grain
// intake, dispatch), the cables, pipes and product lanes that link them (from /api/plant, a SIMULATED
// layout), and high-bay lamps over each shed. A link's dashes move while whatever feeds it is running (a
// machine the backend reports running, or a utility, which is always on); a stopped pump's pipe goes still.
// With Connections on, the focused machine's links light up, the rest dim, and the links its stop would
// travel (the cascade) turn signal orange. Utilities carry no sensor: they never get a status ring.
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Cascade, Factory, Machine, Plant as PlantData } from "../api";
import { C, isRunning } from "../theme";
import { SHED, shedCenter } from "./layout";
import { machineMaterial } from "./geo";
import { occluders } from "./labels";
import { KIND_COLOUR, SACKS, UTIL_AT, UTIL_PARTS, plantRuns, segMatrix, type Run } from "./plantLayout";

const GEO = {
  box: new THREE.BoxGeometry(1, 1, 1),
  cyl: new THREE.CylinderGeometry(0.5, 0.5, 1, 20),
  cone: new THREE.CylinderGeometry(0.5, 0.16, 1, 20),
};
const SEG_GEO = new THREE.CylinderGeometry(0.5, 0.5, 1, 14, 1, true);

/** Pipes, cables and product lanes: lit, painted pipe (its link colour), with the flow dashes glowing. */
function flowMaterial() {
  const m = new THREE.MeshStandardMaterial({ roughness: 0.45, metalness: 0.35, side: THREE.DoubleSide });
  const uTime = { value: 0 };
  m.userData.uTime = uTime;
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = uTime;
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
         uniform float uTime;
         varying vec2 vFUv; varying float vLen; varying float vSpeed; varying vec3 vCol; varying float vGlow;`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         diffuseColor.rgb = vCol * 0.62;
         float fd = fract(vFUv.y * vLen * 2.6 - uTime * vSpeed);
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
const _m = new THREE.Matrix4();
const _q = new THREE.Quaternion();
const _e = new THREE.Euler();

interface Props {
  plant: PlantData;
  factories: Factory[];
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
  /** Connections on: dim what is not about the focused machine */
  show: boolean;
  /** lamp fittings are drawn only with the roofs (they would hang in front of a close camera) */
  overhead: boolean;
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
  overhead,
  focus,
  cascade,
}: Props) {
  const n = factories.length;
  // ---- utilities: one instanced mesh per geometry
  const utils = useMemo(() => {
    const by: Record<"box" | "cyl" | "cone", { m: THREE.Matrix4; c: THREE.Color }[]> = {
      box: [],
      cyl: [],
      cone: [],
    };
    factories.forEach((f, fi) => {
      const c = shedCenter(fi, n);
      for (const u of plant.factories[f.id]?.utilities ?? []) {
        if (u === "db") continue; // drawn with the shed
        const parts = u === "dispatch" && f.id === "C" ? SACKS : (UTIL_PARTS[u] ?? []);
        const [ux, uz] = UTIL_AT[u] ?? [0, 0];
        for (const p of parts) {
          _q.setFromEuler(_e.set(...(p.r ?? [0, 0, 0])));
          by[p.g === "cyl" || p.g === "cone" ? p.g : "box"].push({
            m: new THREE.Matrix4().compose(
              new THREE.Vector3(c.x + ux + p.p[0], p.p[1], c.z + uz + p.p[2]),
              _q.clone(),
              new THREE.Vector3(...p.s),
            ),
            c: new THREE.Color(p.col),
          });
        }
      }
    });
    return by;
  }, [plant, factories, n]);
  const fillUtil = (list: { m: THREE.Matrix4; c: THREE.Color }[]) => (mesh: THREE.InstancedMesh | null) => {
    if (!mesh) return;
    list.forEach((it, i) => {
      mesh.setMatrixAt(i, it.m);
      mesh.setColorAt(i, it.c);
    });
    mesh.count = list.length;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
  };
  const utilMat = useMemo(() => machineMaterial(false, { roughness: 0.6, metalness: 0.35 }), []);
  const utilRefs = useRef<(THREE.InstancedMesh | null)[]>([]);
  useEffect(() => {
    const meshes = utilRefs.current.filter((m): m is THREE.InstancedMesh => m !== null);
    meshes.forEach((m) => occluders.add(m));
    return () => meshes.forEach((m) => occluders.delete(m));
  }, [utils]);

  // ---- links
  const key = machines.map((m) => m.id).join() + Object.keys(pos).length;
  const runs: Run[] = useMemo(
    () => plantRuns(plant, factories, machines, pos),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [plant, factories, key],
  );
  const segs = useMemo(() => runs.flatMap((r, ri) => r.segs.map((s) => ({ s, ri }))), [runs]);
  const geo = useMemo(() => {
    const g = SEG_GEO.clone();
    const k = Math.max(1, segs.length);
    g.setAttribute("aLen", new THREE.InstancedBufferAttribute(new Float32Array(k), 1));
    g.setAttribute("aSpeed", new THREE.InstancedBufferAttribute(new Float32Array(k), 1));
    g.setAttribute("aCol", new THREE.InstancedBufferAttribute(new Float32Array(k * 3), 3));
    g.setAttribute("aGlow", new THREE.InstancedBufferAttribute(new Float32Array(k), 1));
    return g;
  }, [segs.length]);
  const mat = useMemo(() => flowMaterial(), []);
  const flow = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const mesh = flow.current;
    if (!mesh) return;
    segs.forEach(({ s }, i) => {
      mesh.setMatrixAt(i, segMatrix(s, _m));
      (geo.getAttribute("aLen") as THREE.InstancedBufferAttribute).setX(i, s.a.distanceTo(s.b));
    });
    mesh.count = segs.length;
    mesh.instanceMatrix.needsUpdate = true;
    geo.getAttribute("aLen").needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [segs, geo]);

  // per frame: speed (is the source running?), colour and glow (connections / cascade)
  const byId = useMemo(() => Object.fromEntries(machines.map((m) => [m.id, m])), [machines]);
  const hotEdges = useMemo(() => new Set((cascade?.via ?? []).map((e) => `${e.from}>${e.to}`)), [cascade]);
  const accent = useMemo(() => new THREE.Color(C.accent), []);
  const cols = useMemo(() => runs.map((r) => new THREE.Color(KIND_COLOUR[r.edge.kind])), [runs]);
  const glow = useRef<number[]>([]);
  useFrame((_, dt) => {
    mat.userData.uTime.value = 0; // still dashes on the pipes: moving dashes read as flicker
    const spd = geo.getAttribute("aSpeed") as THREE.InstancedBufferAttribute;
    const col = geo.getAttribute("aCol") as THREE.InstancedBufferAttribute;
    const gl = geo.getAttribute("aGlow") as THREE.InstancedBufferAttribute;
    const k = 1 - Math.exp(-dt * 6);
    const target = runs.map((r) => {
      const e = r.edge;
      const hot = hotEdges.has(`${e.from}>${e.to}`);
      const mine = focus !== null && (e.from === focus || e.to === focus);
      if (hot) return 2; // orange
      if (!show) return mine ? 1 : 0.35;
      return mine ? 1 : focus ? 0.05 : 0.6;
    });
    segs.forEach(({ ri }, i) => {
      const r = runs[ri];
      const src = byId[r.edge.from];
      const on = src ? isRunning(src) : r.edge.kind !== "standby"; // a standby pipe carries nothing until needed
      const v = reduced || !on ? 0 : r.edge.kind === "material" ? 0.9 : r.edge.kind === "power" ? 2.2 : 1.4;
      spd.setX(i, v);
      const t = target[ri];
      glow.current[ri] = (glow.current[ri] ?? t) + (t - (glow.current[ri] ?? t)) * k;
      const g = glow.current[ri];
      const c =
        g > 1
          ? cols[ri].clone().lerp(accent, Math.min(1, g - 1))
          : cols[ri].clone().multiplyScalar(0.35 + 0.65 * Math.min(1, g));
      col.setXYZ(i, c.r, c.g, c.b);
      gl.setX(i, Math.min(1, Math.max(0, g - 0.5)));
    });
    spd.needsUpdate = col.needsUpdate = gl.needsUpdate = true;
  });

  // ---- high-bay lamps: a lit fitting under the trusses and a soft pool on the floor
  const lamps = useMemo(
    () =>
      factories.flatMap((_, fi) => {
        const c = shedCenter(fi, n);
        return [-SHED.w / 4, SHED.w / 4].flatMap((x) =>
          [-0.7, 1.1].map((z) => new THREE.Vector3(c.x + x, 0, c.z + z)),
        );
      }),
    [factories, n],
  );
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

  return (
    <group>
      {(Object.keys(utils) as ("box" | "cyl" | "cone")[]).map((g, i) => (
        <instancedMesh
          key={g}
          ref={(m) => {
            utilRefs.current[i] = m;
            fillUtil(utils[g])(m);
          }}
          args={[GEO[g], utilMat, Math.max(1, utils[g].length)]}
          castShadow
          receiveShadow
        />
      ))}
      <instancedMesh ref={flow} args={[geo, mat, Math.max(1, segs.length)]} frustumCulled={false} />
      {lamps.map((p, i) => (
        <group key={i} position={p.toArray()}>
          <mesh position={[0, SHED.roof - 0.42, 0]} visible={overhead}>
            <cylinderGeometry args={[0.13, 0.17, 0.08, 16]} />
            <meshBasicMaterial color="#FFE2B8" toneMapped={false} />
          </mesh>
          <mesh position={[0, SHED.roof - 0.25, 0]} visible={overhead}>
            <cylinderGeometry args={[0.006, 0.006, 0.28, 4]} />
            <meshBasicMaterial color="#2A2C30" />
          </mesh>
          <mesh position={[0, 0.128, 0]} rotation={[-Math.PI / 2, 0, 0]}>
            <planeGeometry args={[2.2, 2.2]} />
            <meshBasicMaterial
              map={pool}
              transparent
              depthWrite={false}
              blending={THREE.AdditiveBlending}
              opacity={0.5}
            />
          </mesh>
        </group>
      ))}
    </group>
  );
}
