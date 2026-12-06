// A machine-side control station on every machine: a post, a push-button box and a three-tier stack light
// (the andon tower found on real shop floors). The lit tier is the machine's state from /api/state: green =
// sounds like itself, amber = watch, red flashing = alert; nothing lit = stopped or no signal; green
// blinking slowly = still learning its normal. The lenses are HDR so the bloom pass makes them glow.
import { useLayoutEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Machine, Shape } from "../api";
import { twinState } from "../theme";
import { GEO, machineMaterial } from "./geo";

/** Where the station stands, beside each shape's footprint (machine-local x, z). */
const AT: Record<Shape, [number, number]> = {
  pump: [-0.62, -0.44],
  motor: [-0.78, -0.5],
  loom: [0.86, -0.4],
  mill: [-0.56, -0.38],
};
const TIER = 0.065;
const TOWER_Y = 1.0; // bottom of the tower
const LENS = [new THREE.Color("#2bd46a"), new THREE.Color("#ffb020"), new THREE.Color("#ff3b12")];

export function StackLights({
  machines,
  pos,
  reduced,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
}) {
  const frame = useRef<THREE.InstancedMesh>(null);
  const lens = useRef<THREE.InstancedMesh>(null);
  const list = machines.filter((m) => pos[m.id]);
  const states = list.map(twinState);
  const key = list.map((m) => m.id).join();

  // static pieces: post, button box, tower base and cap, per machine (5 instances each)
  const pieces = useMemo(() => {
    const out: { p: THREE.Vector3; s: THREE.Vector3; c: string }[] = [];
    list.forEach((m) => {
      const [x, z] = AT[m.shape];
      const b = pos[m.id];
      const at = (dx: number, y: number, dz: number) =>
        new THREE.Vector3(b.x + x + dx, b.y + y, b.z + z + dz);
      out.push({ p: at(0, 0.38, 0), s: new THREE.Vector3(0.045, 0.76, 0.045), c: "#2b2a28" }); // post
      out.push({ p: at(0, 0.84, 0), s: new THREE.Vector3(0.2, 0.2, 0.11), c: "#55534e" }); // button box
      out.push({ p: at(0, 0.97, 0), s: new THREE.Vector3(0.06, 0.06, 0.06), c: "#1d1c1b" }); // tower base
      out.push({
        p: at(0, TOWER_Y + TIER * 3 + 0.015, 0),
        s: new THREE.Vector3(0.078, 0.03, 0.078),
        c: "#1d1c1b",
      }); // cap
      out.push({ p: at(0.04, 0.86, 0.058), s: new THREE.Vector3(0.05, 0.02, 0.05), c: "#b8261a" }); // stop button
    });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, pos]);
  const mat = useMemo(() => machineMaterial(false, { roughness: 0.45, metalness: 0.4 }), []);
  const lensMat = useMemo(() => new THREE.MeshBasicMaterial({ toneMapped: false }), []);

  useLayoutEffect(() => {
    const f = frame.current;
    if (!f) return;
    const q = new THREE.Quaternion();
    const r = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2);
    pieces.forEach((d, i) => {
      // the stop button faces the aisle
      f.setMatrixAt(i, new THREE.Matrix4().compose(d.p, i % 5 === 4 ? r : q, d.s));
      f.setColorAt(i, new THREE.Color(d.c));
    });
    f.count = pieces.length;
    f.instanceMatrix.needsUpdate = true;
    if (f.instanceColor) f.instanceColor.needsUpdate = true;
    const l = lens.current;
    if (!l) return;
    list.forEach((m, i) => {
      const [x, z] = AT[m.shape];
      const b = pos[m.id];
      for (let k = 0; k < 3; k++)
        l.setMatrixAt(
          i * 3 + k,
          new THREE.Matrix4().compose(
            new THREE.Vector3(b.x + x, b.y + TOWER_Y + TIER * (k + 0.5), b.z + z),
            q,
            new THREE.Vector3(0.07, TIER * 0.92, 0.07),
          ),
        );
    });
    l.count = list.length * 3;
    l.instanceMatrix.needsUpdate = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pieces, key, pos]);

  const c = useMemo(() => new THREE.Color(), []);
  useFrame(({ clock }) => {
    const l = lens.current;
    if (!l) return;
    const t = clock.elapsedTime;
    states.forEach((st, i) => {
      const lit = st === "normal" || st === "learning" ? 0 : st === "watch" ? 1 : st === "alert" ? 2 : -1;
      let glow = 3.2;
      if (!reduced) {
        if (st === "alert")
          glow = Math.sin(t * Math.PI * 2.2) > -0.1 ? 5.5 : 0.25; // flashing beacon
        else if (st === "watch") glow = 2.6 + 0.8 * Math.sin(t * 2.2);
        else if (st === "learning") glow = Math.sin(t * 1.4) > 0 ? 2.2 : 0.3;
        else glow = 2.6;
      }
      for (let k = 0; k < 3; k++) {
        c.copy(LENS[k]).multiplyScalar(k === lit ? glow : 0.09);
        l.setColorAt(i * 3 + k, c);
      }
    });
    if (l.instanceColor) l.instanceColor.needsUpdate = true;
  });

  return (
    <group>
      <instancedMesh
        key={`f-${pieces.length}`}
        ref={frame}
        args={[GEO.rbox, mat, Math.max(1, pieces.length)]}
        castShadow
        receiveShadow
        frustumCulled={false}
      />
      <instancedMesh
        key={`l-${list.length}`}
        ref={lens}
        args={[GEO.cyl, lensMat, Math.max(1, list.length * 3)]}
        frustumCulled={false}
      />
    </group>
  );
}
