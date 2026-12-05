// People and traffic, for scale and life only (no data is drawn from them, and none is invented): two
// workers in each shed walk the aisle between the machine rows and stop at a machine now and then; when a
// machine in their shed is in alarm, one of them walks over and stays beside it. A forklift shuttles goods
// along the estate road. Under reduced motion everyone stands still.
import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Machine } from "../api";
import { ROAD, estateExtent, shedCenter } from "./layout";

const BODY = new THREE.CylinderGeometry(0.07, 0.085, 0.36, 10);
const LEGS = new THREE.BoxGeometry(0.12, 0.28, 0.07);
const HEAD = new THREE.SphereGeometry(0.06, 12, 10);
const HAT = new THREE.SphereGeometry(0.068, 12, 8, 0, Math.PI * 2, 0, Math.PI / 2);
const _m = new THREE.Matrix4();
const _q = new THREE.Quaternion();
const _s = new THREE.Vector3(1, 1, 1);

interface Walker {
  fi: number;
  k: number;
  at: THREE.Vector3;
  heading: number;
}

export function Life({
  factories,
  machines,
  pos,
  reduced,
}: {
  factories: Factory[];
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
}) {
  const n = factories.length;
  const walkers = useMemo<Walker[]>(
    () =>
      factories.flatMap((_, fi) =>
        [0, 1].map((k) => {
          const c = shedCenter(fi, n);
          return { fi, k, at: new THREE.Vector3(c.x + (k ? 1.2 : -1.2), 0.12, c.z + 0.05), heading: 0 };
        }),
      ),
    [factories, n],
  );
  const body = useRef<THREE.InstancedMesh>(null);
  const legs = useRef<THREE.InstancedMesh>(null);
  const head = useRef<THREE.InstancedMesh>(null);
  const hat = useRef<THREE.InstancedMesh>(null);
  const alarmIn = useMemo(() => {
    const out: Record<string, string> = {};
    for (const m of machines)
      if ((m.status === "alarm" || m.status === "early_match") && pos[m.id]) out[m.factory] ??= m.id;
    return out;
  }, [machines, pos]);

  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    walkers.forEach((wk, i) => {
      const c = shedCenter(wk.fi, n);
      const f = factories[wk.fi];
      const alarm = wk.k === 0 ? alarmIn[f.id] : undefined;
      let goal: THREE.Vector3;
      if (alarm) {
        const p = pos[alarm];
        goal = new THREE.Vector3(p.x + 0.35, 0.12, p.z + (p.z > c.z ? -0.62 : 0.62)); // stand in the aisle beside it
      } else {
        // walk the aisle end to end, pausing at each end (a slow square wave through a smoothstep)
        const ph = (t * 0.07 + wk.k * 0.5 + wk.fi * 0.21) % 1;
        const s = ph < 0.4 ? ph / 0.4 : ph < 0.5 ? 1 : ph < 0.9 ? 1 - (ph - 0.5) / 0.4 : 0;
        const e = s * s * (3 - 2 * s);
        goal = new THREE.Vector3(c.x - 2.1 + e * 4.2, 0.12, c.z + (wk.k ? 0.12 : -0.02));
      }
      const step = goal.clone().sub(wk.at);
      const dist = step.length();
      const moving = !reduced && dist > 0.03;
      if (moving) {
        const v = Math.min(dist, 0.55 * dt);
        wk.at.addScaledVector(step.normalize(), v);
        wk.heading = Math.atan2(step.x, step.z);
      }
      const bob = moving ? Math.abs(Math.sin(t * 9 + i)) * 0.02 : 0;
      const sway = moving ? Math.sin(t * 9 + i) * 0.25 : 0;
      _q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), wk.heading);
      legs.current?.setMatrixAt(
        i,
        _m.compose(
          new THREE.Vector3(wk.at.x, wk.at.y + 0.14, wk.at.z),
          _q
            .clone()
            .multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), sway * 0.4)),
          _s,
        ),
      );
      body.current?.setMatrixAt(
        i,
        _m.compose(new THREE.Vector3(wk.at.x, wk.at.y + 0.46 + bob, wk.at.z), _q, _s),
      );
      head.current?.setMatrixAt(
        i,
        _m.compose(new THREE.Vector3(wk.at.x, wk.at.y + 0.71 + bob, wk.at.z), _q, _s),
      );
      hat.current?.setMatrixAt(
        i,
        _m.compose(new THREE.Vector3(wk.at.x, wk.at.y + 0.735 + bob, wk.at.z), _q, _s),
      );
    });
    for (const r of [body, legs, head, hat])
      if (r.current) {
        r.current.count = walkers.length;
        r.current.instanceMatrix.needsUpdate = true;
      }
  });

  return (
    <group>
      <instancedMesh ref={legs} args={[LEGS, undefined, walkers.length]} castShadow frustumCulled={false}>
        <meshStandardMaterial color="#2B3038" roughness={0.9} />
      </instancedMesh>
      <instancedMesh ref={body} args={[BODY, undefined, walkers.length]} castShadow frustumCulled={false}>
        <meshStandardMaterial color="#44546A" roughness={0.85} />
      </instancedMesh>
      <instancedMesh ref={head} args={[HEAD, undefined, walkers.length]} frustumCulled={false}>
        <meshStandardMaterial color="#8D6A52" roughness={0.8} />
      </instancedMesh>
      <instancedMesh ref={hat} args={[HAT, undefined, walkers.length]} frustumCulled={false}>
        <meshStandardMaterial color="#B59A45" roughness={0.6} />
      </instancedMesh>
      <Forklift n={n} reduced={reduced} />
    </group>
  );
}

/** A forklift with a pallet, driving between the sheds' gates along the near lane of the road. */
function Forklift({ n, reduced }: { n: number; reduced: boolean }) {
  const g = useRef<THREE.Group>(null);
  const ext = estateExtent(n);
  const x0 = ext.minX + 1.6,
    x1 = ext.maxX - 1.2;
  const z = ROAD.z - 0.45;
  const st = useRef({ x: x0, dir: 1, wait: 0 });
  useFrame((_, dt) => {
    const grp = g.current;
    if (!grp || reduced) return;
    const s = st.current;
    if (s.wait > 0) s.wait -= dt;
    else {
      s.x += s.dir * dt * 0.7;
      // stop for a few seconds at each shed's gate, then drive on
      for (let fi = 0; fi < n; fi++) {
        const gx = shedCenter(fi, n).x;
        if (Math.abs(s.x - gx) < dt * 0.7 && s.wait <= 0) s.wait = 2.5;
      }
      if (s.x > x1 || s.x < x0) {
        s.dir *= -1;
        s.x = Math.min(x1, Math.max(x0, s.x));
      }
    }
    grp.position.set(s.x, 0.02, z);
    grp.rotation.y = s.dir > 0 ? Math.PI / 2 : -Math.PI / 2;
  });
  const Y = "#8A7A3A";
  return (
    <group ref={g} position={[x0, 0.02, z]} rotation={[0, Math.PI / 2, 0]}>
      <mesh position={[0, 0.2, -0.05]} castShadow>
        <boxGeometry args={[0.36, 0.22, 0.55]} />
        <meshStandardMaterial color={Y} roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.2, -0.36]} castShadow>
        <boxGeometry args={[0.36, 0.26, 0.12]} />
        <meshStandardMaterial color="#3A3C40" />
      </mesh>
      {[-0.15, 0.15].map((x) => (
        <mesh key={x} position={[x, 0.48, -0.12]}>
          <boxGeometry args={[0.025, 0.36, 0.025]} />
          <meshStandardMaterial color="#2F3237" />
        </mesh>
      ))}
      <mesh position={[0, 0.67, -0.12]}>
        <boxGeometry args={[0.34, 0.025, 0.36]} />
        <meshStandardMaterial color="#2F3237" />
      </mesh>
      {[-0.13, 0.13].map((x) => (
        <mesh key={x} position={[x, 0.56, 0.24]} castShadow>
          <boxGeometry args={[0.035, 0.7, 0.035]} />
          <meshStandardMaterial color="#4B4F55" />
        </mesh>
      ))}
      <mesh position={[0, 0.14, 0.42]} castShadow>
        <boxGeometry args={[0.4, 0.06, 0.34]} />
        <meshStandardMaterial color="#4A3B2A" />
      </mesh>
      <mesh position={[0, 0.3, 0.42]} castShadow>
        <boxGeometry args={[0.34, 0.26, 0.3]} />
        <meshStandardMaterial color="#6B5A44" />
      </mesh>
      {[-0.19, 0.19].flatMap((x) =>
        [-0.22, 0.14].map((zz) => (
          <mesh key={`${x}${zz}`} position={[x, 0.08, zz]} rotation={[0, 0, Math.PI / 2]}>
            <cylinderGeometry args={[0.08, 0.08, 0.06, 12]} />
            <meshStandardMaterial color="#1E2023" />
          </mesh>
        )),
      )}
    </group>
  );
}
