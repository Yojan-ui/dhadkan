// Effects that ride on the machines (they read each machine's shake offset, written by Machines):
//  - a heat glow on the part the diagnosis blames, on a machine in alarm only, and only when a fault has a
//    name (fault_name / known_fault / registry): bearing -> the motor end, loose belt -> the belt,
//    imbalance -> the impeller or rotor, clog -> the inlet. No named fault, no glow.
//  - water flowing in a pump's inlet and outlet pipes while it is reported running (dashes, eased to a stop).
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Machine } from "../api";
import { C, isRunning } from "../theme";
import { useKeyed } from "./fx";
import { SHAPES, faultZone, partMatrix, type Geo, type Part } from "./layout";
import { UNIT_CONE, UNIT_CYL, UNIT_BOX } from "./static";

const GEOS: Record<Geo, THREE.BufferGeometry> = { box: UNIT_BOX, cyl: UNIT_CYL, cone: UNIT_CONE };

export function machineFault(m: Machine): string | null {
  return m.fault_name?.en ?? m.known_fault ?? m.registry?.fault ?? null;
}
export const isAlerting = (m: Machine) => m.status === "alarm" || m.status === "early_match";

export function FaultGlow({
  machines,
  pos,
  offs,
  reduced,
  skip = null,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  offs: React.RefObject<THREE.Vector3[]>;
  reduced: boolean;
  /** the machine in X-ray glows from the inside instead */
  skip?: string | null;
}) {
  const hot = machines
    .map((m, mi) => ({
      m,
      mi,
      zone: isAlerting(m) && pos[m.id] && m.id !== skip ? faultZone(machineFault(m)) : null,
    }))
    .filter((x) => x.zone);
  const key = hot.map((h) => h.m.id + h.zone).join();
  const list = useKeyed(key, () => {
    const by: Record<Geo, { mi: number; base: THREE.Vector3; part: Part }[]> = { box: [], cyl: [], cone: [] };
    for (const h of hot)
      for (const part of SHAPES[h.m.shape].parts)
        if (part.zone === h.zone)
          by[part.g].push({
            mi: h.mi,
            base: pos[h.m.id],
            part: { ...part, s: [part.s[0] * 1.12 + 0.02, part.s[1] * 1.08 + 0.02, part.s[2] * 1.12 + 0.02] },
          });
    return by;
  });
  const mat = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(C.accent).multiplyScalar(1.6),
        transparent: true,
        opacity: 0.5,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        toneMapped: false,
      }),
    [],
  );
  useEffect(() => () => mat.dispose(), [mat]);
  const refs = {
    box: useRef<THREE.InstancedMesh>(null),
    cyl: useRef<THREE.InstancedMesh>(null),
    cone: useRef<THREE.InstancedMesh>(null),
  };
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const zero = useMemo(() => new THREE.Vector3(), []);
  useFrame(({ clock }) => {
    mat.opacity = reduced ? 0.45 : 0.32 + 0.2 * Math.sin(clock.elapsedTime * 3.2);
    (Object.keys(list) as Geo[]).forEach((g) => {
      const mesh = refs[g].current;
      if (!mesh) return;
      list[g].forEach((it, i) =>
        mesh.setMatrixAt(i, partMatrix(it.base, it.part, offs.current?.[it.mi] ?? zero, tmp)),
      );
      mesh.count = list[g].length;
      mesh.instanceMatrix.needsUpdate = true;
    });
  });
  return (
    <group>
      {(Object.keys(GEOS) as Geo[]).map((g) => (
        <instancedMesh
          key={g}
          ref={refs[g]}
          args={[GEOS[g], mat, Math.max(1, list[g].length)]}
          frustumCulled={false}
          renderOrder={5}
        />
      ))}
    </group>
  );
}

const FLOW_VS = /* glsl */ `
attribute float aRun; attribute float aLen; attribute float aDir;
varying vec2 vUv; varying float vRun; varying float vLen; varying float vDir;
void main() {
  vUv = uv; vRun = aRun; vLen = aLen; vDir = aDir;
  gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
}`;
const FLOW_FS = /* glsl */ `
uniform float uTime; varying vec2 vUv; varying float vRun; varying float vLen; varying float vDir;
void main() {
  float d = fract(vUv.y * vLen * 3.0 - uTime * 0.9 * vDir);
  float dash = smoothstep(0.55, 0.62, d) * (1.0 - smoothstep(0.86, 0.93, d));
  float a = dash * vRun * 0.85;
  if (a < 0.02) discard;
  gl_FragColor = vec4(0.62, 0.74, 0.82, a);
}`;
const ROT = {
  x: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -Math.PI / 2),
  y: new THREE.Quaternion(),
  z: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2),
};

export function Flows({
  machines,
  pos,
  offs,
  cuts,
  fIndex,
  reduced,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  offs: React.RefObject<THREE.Vector3[]>;
  cuts: boolean[];
  fIndex: Record<string, number>;
  reduced: boolean;
}) {
  const key = machines.map((m) => m.id + m.shape).join() + Object.keys(pos).length;
  const list = useKeyed(key, () =>
    machines.flatMap((m, mi) =>
      pos[m.id] ? SHAPES[m.shape].flows.map((f) => ({ mi, m, f, base: pos[m.id] })) : [],
    ),
  );
  const geo = useMemo(() => {
    const g = new THREE.CylinderGeometry(0.5, 0.5, 1, 12, 1, true);
    const n = Math.max(1, list.length);
    g.setAttribute("aRun", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    g.setAttribute("aLen", new THREE.InstancedBufferAttribute(new Float32Array(list.map((x) => x.f.len)), 1));
    g.setAttribute("aDir", new THREE.InstancedBufferAttribute(new Float32Array(list.map((x) => x.f.dir)), 1));
    return g;
  }, [list]);
  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: FLOW_VS,
        fragmentShader: FLOW_FS,
        uniforms: { uTime: { value: 0 } },
        transparent: true,
        depthWrite: false,
      }),
    [],
  );
  useEffect(() => () => geo.dispose(), [geo]);
  useEffect(() => () => mat.dispose(), [mat]);
  const ref = useRef<THREE.InstancedMesh>(null);
  const run = useRef<number[]>([]);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const v = useMemo(() => new THREE.Vector3(), []);
  const s = useMemo(() => new THREE.Vector3(), []);
  const zero = useMemo(() => new THREE.Vector3(), []);
  useFrame(({ clock }, dt) => {
    const mesh = ref.current;
    if (!mesh) return;
    mesh.visible = !reduced;
    mat.uniforms.uTime.value = clock.elapsedTime;
    const ra = geo.getAttribute("aRun") as THREE.InstancedBufferAttribute;
    const k = 1 - Math.exp(-dt * 1.5);
    list.forEach((it, i) => {
      const on =
        isRunning(it.m) && !cuts[fIndex[it.m.factory] ?? 0] && it.m.operating?.sensor !== "lost" ? 1 : 0;
      run.current[i] = (run.current[i] ?? on) + (on - (run.current[i] ?? on)) * k;
      ra.setX(i, run.current[i]);
      const o = offs.current?.[it.mi] ?? zero;
      v.set(it.base.x + it.f.p[0] + o.x, it.base.y + it.f.p[1] + o.y, it.base.z + it.f.p[2] + o.z);
      mesh.setMatrixAt(i, tmp.compose(v, ROT[it.f.axis], s.set(it.f.radius * 2, it.f.len, it.f.radius * 2)));
    });
    mesh.count = list.length;
    mesh.instanceMatrix.needsUpdate = true;
    ra.needsUpdate = true;
  });
  return (
    <instancedMesh
      ref={ref}
      args={[geo, mat, Math.max(1, list.length)]}
      frustumCulled={false}
      renderOrder={4}
    />
  );
}
