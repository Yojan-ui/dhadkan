// Inside one machine (double click, or "Inside" in the machine panel): its casing turns to a fresnel ghost
// in the dark palette, and what is inside shows: the motor's shaft and rotor, the bearings at both ends,
// the impeller / gears / stones, all turning at the ASSUMED nameplate speed while the machine is reported
// running. The sensor sits where it is clipped on, with a thin line to the shed's gateway. When the
// diagnosis names a fault, the part it blames glows orange and gets a callout (DOM, in Scene).
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { store, type Machine, type Shape } from "../api";
import { C, isRunning } from "../theme";
import { SHAPES, bladeMatrix, discMatrix, partMatrix, type Geo, type Zone } from "./layout";
import { MOUNT, gatewayAt } from "./Sensors";
import { UNIT_BOX, UNIT_CONE, UNIT_CYL } from "./static";

const H = Math.PI / 2;
const VIS_SPEED = 0.025; // same as Machines
interface Inner {
  kind: "shaft" | "bearing" | "rotor" | "disc";
  p: [number, number, number];
  axis: "x" | "y" | "z";
  r: number;
  len: number;
  zone?: Zone;
  ratio: number;
  /** the drive-end bearing (the one a "motor bearing" callout points at) */
  de?: boolean;
}
const INSIDE: Record<Shape, Inner[]> = {
  pump: [
    { kind: "shaft", p: [-0.22, 0.36, 0], axis: "x", r: 0.025, len: 1.15, ratio: 1 },
    { kind: "rotor", p: [-0.32, 0.36, 0], axis: "x", r: 0.13, len: 0.42, ratio: 1, zone: "motor" },
    { kind: "bearing", p: [-0.03, 0.36, 0], axis: "x", r: 0.06, len: 0, ratio: 1, zone: "motor", de: true },
    { kind: "bearing", p: [-0.62, 0.36, 0], axis: "x", r: 0.06, len: 0, ratio: 1, zone: "motor" },
    { kind: "disc", p: [0.36, 0.38, 0.02], axis: "z", r: 0.2, len: 0.05, ratio: 1, zone: "rotor" },
  ],
  motor: [
    { kind: "shaft", p: [-0.38, 0.32, 0.02], axis: "z", r: 0.025, len: 0.7, ratio: 1 },
    { kind: "rotor", p: [-0.38, 0.32, -0.02], axis: "z", r: 0.13, len: 0.36, ratio: 1, zone: "motor" },
    {
      kind: "bearing",
      p: [-0.38, 0.32, 0.2],
      axis: "z",
      r: 0.055,
      len: 0,
      ratio: 1,
      zone: "motor",
      de: true,
    },
    { kind: "bearing", p: [-0.38, 0.32, -0.24], axis: "z", r: 0.055, len: 0, ratio: 1, zone: "motor" },
    { kind: "shaft", p: [0.3, 0.7, 0.04], axis: "z", r: 0.025, len: 0.6, ratio: 0.5 },
    { kind: "disc", p: [0.3, 0.7, -0.05], axis: "z", r: 0.36, len: 0.22, ratio: 0.5, zone: "rotor" },
  ],
  loom: [
    { kind: "shaft", p: [-1.02, 0.2, 0.36], axis: "x", r: 0.022, len: 0.5, ratio: 1 },
    { kind: "rotor", p: [-1.05, 0.2, 0.36], axis: "x", r: 0.09, len: 0.3, ratio: 1, zone: "motor" },
    {
      kind: "bearing",
      p: [-0.88, 0.2, 0.36],
      axis: "x",
      r: 0.045,
      len: 0,
      ratio: 1,
      zone: "motor",
      de: true,
    },
    { kind: "bearing", p: [-1.2, 0.2, 0.36], axis: "x", r: 0.045, len: 0, ratio: 1, zone: "motor" },
    { kind: "disc", p: [-0.92, 0.34, 0.0], axis: "x", r: 0.1, len: 0.04, ratio: 0.32, zone: "rotor" },
    { kind: "disc", p: [-0.92, 0.24, 0.12], axis: "x", r: 0.06, len: 0.04, ratio: 1, zone: "rotor" },
  ],
  mill: [
    { kind: "shaft", p: [0.75, 0.2, -0.05], axis: "x", r: 0.025, len: 0.6, ratio: 1 },
    { kind: "rotor", p: [0.82, 0.2, -0.05], axis: "x", r: 0.1, len: 0.32, ratio: 1, zone: "motor" },
    { kind: "bearing", p: [0.62, 0.2, -0.05], axis: "x", r: 0.05, len: 0, ratio: 1, zone: "motor", de: true },
    { kind: "bearing", p: [1.0, 0.2, -0.05], axis: "x", r: 0.05, len: 0, ratio: 1, zone: "motor" },
    { kind: "disc", p: [0, 0.62, 0], axis: "y", r: 0.36, len: 0.08, ratio: 0.35, zone: "rotor" }, // runner stone
    { kind: "disc", p: [0, 0.72, 0], axis: "y", r: 0.36, len: 0.08, ratio: 0, zone: "rotor" }, // bed stone
    { kind: "shaft", p: [0, 0.5, 0], axis: "y", r: 0.03, len: 0.4, ratio: 0.35 },
  ],
};

/** The words for where a fault sits, by zone and machine. */
export function zoneWords(zone: Zone | null, shape: Shape) {
  if (zone === "motor") return "motor bearing, drive end";
  if (zone === "belt") return "belt drive";
  if (zone === "inlet") return shape === "mill" ? "hopper feed" : "inlet";
  if (zone === "rotor")
    return shape === "loom"
      ? "gearbox"
      : shape === "mill"
        ? "mill stones"
        : shape === "pump"
          ? "impeller"
          : "blower wheel";
  return "";
}

/** Where to pin the callout for a zone (machine coordinates). */
export function zoneAnchor(shape: Shape, zone: Zone | null): THREE.Vector3 {
  const inner = INSIDE[shape].find((x) => x.zone === zone && (zone !== "motor" || x.de));
  if (inner) return new THREE.Vector3(...inner.p);
  const part = SHAPES[shape].parts.find((p) => p.zone === zone);
  return part ? new THREE.Vector3(...part.p) : new THREE.Vector3(0, 0.8, 0);
}

const FRESNEL_VS = /* glsl */ `
varying vec3 vN; varying vec3 vV;
void main() {
  vec4 wp = modelMatrix * instanceMatrix * vec4(position, 1.0);
  vN = normalize(mat3(modelMatrix) * mat3(instanceMatrix) * normal);
  vV = normalize(cameraPosition - wp.xyz);
  gl_Position = projectionMatrix * viewMatrix * wp;
}`;
const FRESNEL_FS = /* glsl */ `
uniform vec3 uEdge; uniform vec3 uCore;
varying vec3 vN; varying vec3 vV;
void main() {
  float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.2);
  gl_FragColor = vec4(mix(uCore, uEdge, f) * 1.25, 0.06 + 0.7 * f);
}`;
const GEOS: Record<Geo, THREE.BufferGeometry> = { box: UNIT_BOX, cyl: UNIT_CYL, cone: UNIT_CONE };
const ALIGN = {
  x: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -H),
  y: new THREE.Quaternion(),
  z: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), H),
};
const AXIS = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 1, 0), z: new THREE.Vector3(0, 0, 1) };

export function XRay({
  m,
  base,
  zone,
  rpm,
  reduced,
  fi,
  nf,
}: {
  m: Machine;
  base: THREE.Vector3;
  zone: Zone | null;
  rpm: number;
  reduced: boolean;
  fi: number;
  nf: number;
}) {
  const shape = SHAPES[m.shape];
  const ghost = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: FRESNEL_VS,
        fragmentShader: FRESNEL_FS,
        uniforms: {
          uEdge: { value: new THREE.Color("#B4BAC2") },
          uCore: { value: new THREE.Color("#1A1C20") },
        },
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    [],
  );
  const hot = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(C.accent).multiplyScalar(1.5),
        toneMapped: false,
      }),
    [],
  );
  const steel = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#A7ACB2", roughness: 0.3, metalness: 0.8 }),
    [],
  );
  const copper = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#6E5640", roughness: 0.5, metalness: 0.6 }),
    [],
  );
  const blade = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#55524E", roughness: 0.5, metalness: 0.5 }),
    [],
  );
  const torus = useMemo(() => new THREE.TorusGeometry(1, 0.32, 10, 24), []);
  useEffect(
    () => () => [ghost, hot, steel, copper, blade, torus].forEach((o) => o.dispose()),
    [ghost, hot, steel, copper, blade, torus],
  );

  const shell = {
    box: useRef<THREE.InstancedMesh>(null),
    cyl: useRef<THREE.InstancedMesh>(null),
    cone: useRef<THREE.InstancedMesh>(null),
  };
  const byGeo = useMemo(() => {
    const out: Record<Geo, typeof shape.parts> = { box: [], cyl: [], cone: [] };
    shape.parts.forEach((p) => out[p.g].push(p));
    return out;
  }, [shape]);
  const inner = INSIDE[m.shape];
  const innerRefs = useRef<(THREE.Object3D | null)[]>([]);
  const discs = useRef<THREE.InstancedMesh>(null);
  const blades = useRef<THREE.InstancedMesh>(null);
  const bladeList = useMemo(
    () => shape.spin.flatMap((s, si) => Array.from({ length: s.blades ?? 1 }, (_, k) => ({ si, k }))),
    [shape],
  );
  const group = useRef<THREE.Group>(null);
  const angle = useRef(0);
  const speed = useRef(1);
  const live = useRef(0);
  const off = useMemo(() => new THREE.Vector3(), []);
  const zero = useMemo(() => new THREE.Vector3(), []);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const q = useMemo(() => new THREE.Quaternion(), []);

  useFrame(({ clock }, dt) => {
    const run = isRunning(m) ? 1 : 0;
    speed.current += (run - speed.current) * (1 - Math.exp(-dt * 1.4));
    const w = (rpm / 60) * 2 * Math.PI * VIS_SPEED;
    if (!reduced) angle.current += w * speed.current * dt;
    live.current += ((store.frame[m.id]?.risk ?? 0) - live.current) * (1 - Math.exp(-dt * 4));
    const a = reduced
      ? 0
      : (0.002 + 0.045 * THREE.MathUtils.smoothstep(live.current, 0.85, 1.15)) * speed.current;
    const t = clock.elapsedTime;
    group.current?.position.set(a * Math.sin(t * 47), a * 0.4 * Math.sin(t * 59), a * Math.sin(t * 53));
    (Object.keys(byGeo) as Geo[]).forEach((g) => {
      const mesh = shell[g].current;
      if (!mesh) return;
      byGeo[g].forEach((p, i) => mesh.setMatrixAt(i, partMatrix(zero, p, zero, tmp)));
      mesh.count = byGeo[g].length;
      mesh.instanceMatrix.needsUpdate = true;
    });
    inner.forEach((it, i) => {
      const o = innerRefs.current[i];
      if (!o) return;
      q.setFromAxisAngle(AXIS[it.axis], angle.current * it.ratio).multiply(ALIGN[it.axis]);
      o.quaternion.copy(q);
    });
    const d = discs.current,
      b = blades.current;
    if (d && b) {
      shape.spin.forEach((s, i) =>
        d.setMatrixAt(i, discMatrix(zero, s, angle.current * s.ratio, off.set(0, 0, 0), tmp)),
      );
      bladeList.forEach(({ si, k }, j) =>
        b.setMatrixAt(
          j,
          bladeMatrix(zero, shape.spin[si], angle.current * shape.spin[si].ratio, k, off.set(0, 0, 0), tmp),
        ),
      );
      d.count = shape.spin.length;
      b.count = bladeList.length;
      d.instanceMatrix.needsUpdate = b.instanceMatrix.needsUpdate = true;
    }
  });

  // the sensor where it is clipped on, and a thin line to the gateway on the front wall
  const mount = MOUNT[m.shape];
  const gw = gatewayAt(fi, nf);
  const gwKey = `${gw.x},${gw.z}`;
  const line = useMemo(() => {
    const a = new THREE.Vector3(base.x + mount[0], base.y + mount[1] + 0.05, base.z + mount[2]);
    const [gx, gz] = gwKey.split(",").map(Number);
    const g = new THREE.Vector3(gx, 1.0, gz);
    const mid = a
      .clone()
      .lerp(g, 0.5)
      .setY(Math.max(a.y, g.y) + 0.9);
    const geo = new THREE.BufferGeometry().setFromPoints(
      new THREE.QuadraticBezierCurve3(a, mid, g).getPoints(40),
    );
    const l = new THREE.Line(
      geo,
      new THREE.LineDashedMaterial({ color: "#8A8E95", dashSize: 0.08, gapSize: 0.06 }),
    );
    l.computeLineDistances();
    return l;
  }, [base, mount, gwKey]);
  useEffect(
    () => () => {
      line.geometry.dispose();
      (line.material as THREE.Material).dispose();
    },
    [line],
  );

  return (
    <group>
      <group position={base.toArray()}>
        <group ref={group}>
          {(Object.keys(GEOS) as Geo[]).map((g) => (
            <instancedMesh
              key={g}
              ref={shell[g]}
              args={[GEOS[g], ghost, Math.max(1, byGeo[g].length)]}
              frustumCulled={false}
              renderOrder={7}
            />
          ))}
          {inner.map((it, i) => {
            const isHot = zone !== null && it.zone === zone && (it.kind === "bearing" || zone !== "motor");
            const mat = isHot ? hot : it.kind === "rotor" ? copper : steel;
            return (
              <group
                key={i}
                position={it.p}
                ref={(o) => {
                  innerRefs.current[i] = o;
                }}
              >
                {it.kind === "bearing" ? (
                  <mesh geometry={torus} material={mat} scale={[it.r, it.r, it.r]} rotation={[H, 0, 0]} />
                ) : (
                  <mesh geometry={UNIT_CYL} material={mat} scale={[it.r * 2, it.len, it.r * 2]} />
                )}
                {it.kind === "disc" && (
                  <mesh geometry={UNIT_BOX} material={blade} scale={[it.r * 1.9, it.len + 0.01, 0.03]} />
                )}
              </group>
            );
          })}
          <instancedMesh
            ref={discs}
            args={[UNIT_CYL, steel, Math.max(1, shape.spin.length)]}
            frustumCulled={false}
          />
          <instancedMesh
            ref={blades}
            args={[UNIT_BOX, blade, Math.max(1, bladeList.length)]}
            frustumCulled={false}
          />
        </group>
      </group>
      <primitive object={line} />
    </group>
  );
}
