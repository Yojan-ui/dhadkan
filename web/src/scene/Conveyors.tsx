// One conveyor per shed, laid where the SIMULATED plant layout puts it (from -> to, goods ride that way):
// steel frame and legs, end rollers, a belt whose surface moves, and goods on it (cloth rolls in the
// weaving shed, flour sacks in the mill, crates elsewhere). Scenery that obeys the data: a shed's conveyor
// runs only while at least one of its machines is reported running (and not in a power cut), and coasts
// to a stop otherwise. One instanced mesh per kind of part; positions are written in useFrame.
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Machine, Plant } from "../api";
import { isRunning } from "../theme";
import { SHED, shedCenter } from "./layout";

const H = 0.42; // belt height
const W = 0.34; // belt width
const ITEMS = 7;
const SPEED = 0.32; // m/s on screen
type Goods = "roll" | "crate" | "sack";
const SIZE: Record<Goods, [number, number, number]> = {
  sack: [0.26, 0.13, 0.2],
  crate: [0.22, 0.18, 0.22],
  roll: [0.16, 0.16, 0.3],
};

const BELT_VS = /* glsl */ `
attribute float aOffset; attribute float aLen;
varying vec2 vUv; varying float vOffset; varying float vLen;
void main() {
  vUv = uv; vOffset = aOffset; vLen = aLen;
  gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
}`;
const BELT_FS = /* glsl */ `
varying vec2 vUv; varying float vOffset; varying float vLen;
void main() {
  float slat = step(0.86, fract((vUv.x - vOffset) * vLen * 4.0));
  gl_FragColor = vec4(mix(vec3(0.085, 0.09, 0.095), vec3(0.2, 0.21, 0.22), slat), 1.0);
}`;

interface Line {
  m: THREE.Matrix4; // local (x along the belt, z across) -> world
  len: number;
  goods: Goods;
}

function lines(factories: Factory[], machines: Machine[], plant: Plant | undefined): Line[] {
  const n = factories.length;
  return factories.map((f, i) => {
    const c = shedCenter(i, n);
    const cv = plant?.factories[f.id]?.conveyor;
    const from = cv?.from ?? [-SHED.w / 2 + 0.55, -SHED.d / 2 + 0.42];
    const to = cv?.to ?? [SHED.w / 2 - 0.55, -SHED.d / 2 + 0.42];
    const dx = to[0] - from[0],
      dz = to[1] - from[1];
    const len = Math.hypot(dx, dz);
    const m = new THREE.Matrix4().compose(
      new THREE.Vector3(c.x + from[0], 0, c.z + from[1]),
      new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.atan2(-dz, dx)),
      new THREE.Vector3(1, 1, 1),
    );
    const goods: Goods =
      cv?.goods ?? (machines.some((x) => x.factory === f.id && x.shape === "mill") ? "sack" : "crate");
    return { m, len, goods };
  });
}

export function Conveyors({
  factories,
  machines,
  plant,
  cuts,
  reduced,
}: {
  factories: Factory[];
  machines: Machine[];
  plant: Plant | undefined;
  cuts: boolean[];
  reduced: boolean;
}) {
  const n = factories.length;
  const frame = useRef<THREE.InstancedMesh>(null);
  const rollers = useRef<THREE.InstancedMesh>(null);
  const belt = useRef<THREE.InstancedMesh>(null);
  const goods = useRef<THREE.InstancedMesh>(null);
  const rolls = useRef<THREE.InstancedMesh>(null);
  const speed = useRef<number[]>([]);
  const travel = useRef<number[]>([]);
  const spin = useRef<number[]>([]);
  const ls = useMemo(() => lines(factories, machines, plant), [factories, machines, plant]);

  const frameParts = useMemo(() => {
    const out: THREE.Matrix4[] = [];
    const q = new THREE.Quaternion();
    ls.forEach((l) => {
      const box = (x: number, y: number, z: number, sx: number, sy: number, sz: number) =>
        out.push(
          l.m
            .clone()
            .multiply(
              new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), q, new THREE.Vector3(sx, sy, sz)),
            ),
        );
      for (const dz of [-W / 2 - 0.02, W / 2 + 0.02]) box(l.len / 2, H - 0.03, dz, l.len + 0.1, 0.09, 0.04);
      for (let x = 0.1; x <= l.len - 0.05; x += l.len / 4)
        for (const dz of [-W / 2, W / 2]) box(x, (H - 0.08) / 2 + 0.12, dz, 0.05, H - 0.08, 0.05);
      box(l.len + 0.12, 0.38, W / 2 + 0.16, 0.24, 0.5, 0.12); // drive gearbox
    });
    return out;
  }, [ls]);

  const beltMat = useMemo(
    () => new THREE.ShaderMaterial({ vertexShader: BELT_VS, fragmentShader: BELT_FS }),
    [],
  );
  const frameMat = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#4A4F56", roughness: 0.45, metalness: 0.65 }),
    [],
  );
  const rollerMat = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#9EA3A9", roughness: 0.3, metalness: 0.8 }),
    [],
  );
  const goodsMat = useMemo(() => new THREE.MeshStandardMaterial({ roughness: 0.85, metalness: 0 }), []);
  const rollerGeo = useMemo(
    () => new THREE.CylinderGeometry(0.05, 0.05, W + 0.02, 14).rotateX(Math.PI / 2),
    [],
  );
  const box = useMemo(() => new THREE.BoxGeometry(1, 1, 1), []);
  const roll = useMemo(() => new THREE.CylinderGeometry(0.5, 0.5, 1, 14).rotateX(Math.PI / 2), []);
  const plane = useMemo(() => {
    const g = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
    g.setAttribute("aOffset", new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, n)), 1));
    g.setAttribute("aLen", new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, n)), 1));
    return g;
  }, [n]);

  useEffect(
    () => () =>
      [beltMat, frameMat, rollerMat, goodsMat, rollerGeo, box, roll, plane].forEach((o) => o.dispose()),
    [beltMat, frameMat, rollerMat, goodsMat, rollerGeo, box, roll, plane],
  );
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const loc = useMemo(() => new THREE.Matrix4(), []);
  const q = useMemo(() => new THREE.Quaternion(), []);
  const v = useMemo(() => new THREE.Vector3(), []);
  const sc = useMemo(() => new THREE.Vector3(), []);
  const z = useMemo(() => new THREE.Vector3(0, 0, 1), []);
  const colors = useMemo(
    () => ({
      sack: new THREE.Color("#D9CDB2"),
      crate: new THREE.Color("#7B6347"),
      roll: new THREE.Color("#BDB4A2"),
    }),
    [],
  );
  const painted = useRef(false);

  useFrame((_, dt) => {
    const coast = 1 - Math.exp(-dt * 1.2);
    const fr = frame.current,
      ro = rollers.current,
      be = belt.current,
      go = goods.current,
      rl = rolls.current;
    if (!fr || !ro || !be || !go || !rl) return;
    if (!painted.current) {
      frameParts.forEach((m, i) => fr.setMatrixAt(i, m));
      fr.count = frameParts.length;
      fr.instanceMatrix.needsUpdate = true;
      fr.computeBoundingSphere();
    }
    const offA = plane.getAttribute("aOffset") as THREE.InstancedBufferAttribute;
    const lenA = plane.getAttribute("aLen") as THREE.InstancedBufferAttribute;
    factories.forEach((f, fi) => {
      const l = ls[fi];
      const on = !cuts[fi] && machines.some((m) => m.factory === f.id && isRunning(m)) ? 1 : 0;
      speed.current[fi] = (speed.current[fi] ?? on) + (on - (speed.current[fi] ?? on)) * coast;
      const s = reduced ? 0 : speed.current[fi] * SPEED;
      travel.current[fi] = ((travel.current[fi] ?? 0) + s * dt) % l.len;
      spin.current[fi] = (spin.current[fi] ?? 0) + (s / 0.05) * dt;
      offA.setX(fi, travel.current[fi] / l.len);
      lenA.setX(fi, l.len);
      be.setMatrixAt(
        fi,
        tmp
          .copy(l.m)
          .multiply(loc.compose(v.set(l.len / 2, H + 0.026, 0), q.identity(), sc.set(l.len, 1, W))),
      );
      [0, l.len].forEach((x, j) => {
        q.setFromAxisAngle(z, -spin.current[fi]);
        ro.setMatrixAt(
          fi * 2 + j,
          tmp.copy(l.m).multiply(loc.compose(v.set(x, H - 0.03, 0), q, sc.set(1, 1, 1))),
        );
      });
      q.identity();
      const size = SIZE[l.goods];
      for (let k = 0; k < ITEMS; k++) {
        const x = (travel.current[fi] + (k * l.len) / ITEMS) % l.len;
        const isRoll = l.goods === "roll";
        if (isRoll) q.setFromAxisAngle(z, -spin.current[fi] * 0.3);
        tmp.copy(l.m).multiply(loc.compose(v.set(x, H + 0.03 + size[1] / 2, 0), q, sc.set(...size)));
        (isRoll ? rl : go).setMatrixAt(fi * ITEMS + k, tmp);
        (isRoll ? go : rl).setMatrixAt(fi * ITEMS + k, loc.makeScale(0, 0, 0));
        if (!painted.current) {
          go.setColorAt(fi * ITEMS + k, colors[l.goods]);
          rl.setColorAt(fi * ITEMS + k, colors[l.goods]);
        }
      }
      q.identity();
    });
    be.count = n;
    ro.count = n * 2;
    go.count = rl.count = n * ITEMS;
    be.instanceMatrix.needsUpdate = ro.instanceMatrix.needsUpdate = go.instanceMatrix.needsUpdate = true;
    rl.instanceMatrix.needsUpdate = true;
    offA.needsUpdate = lenA.needsUpdate = true;
    if (!painted.current && go.instanceColor) go.instanceColor.needsUpdate = true;
    if (!painted.current && rl.instanceColor) rl.instanceColor.needsUpdate = true;
    painted.current = true;
  });

  return (
    <group>
      <instancedMesh
        ref={frame}
        args={[box, frameMat, Math.max(1, frameParts.length)]}
        castShadow
        receiveShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={rollers}
        args={[rollerGeo, rollerMat, Math.max(1, n * 2)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh ref={belt} args={[plane, beltMat, Math.max(1, n)]} frustumCulled={false} />
      <instancedMesh
        ref={rolls}
        args={[roll, goodsMat, Math.max(1, n * ITEMS)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={goods}
        args={[box, goodsMat, Math.max(1, n * ITEMS)]}
        castShadow
        receiveShadow
        frustumCulled={false}
      />
    </group>
  );
}
