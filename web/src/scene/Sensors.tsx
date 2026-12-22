// Sensors as the data sees them. A small sensor node on each machine with one LED:
//   live      steady green (no flash on a new reading: the owner asked for nothing that blinks)
//   stale     dim and steady: the sensor is there but nothing new came (the machine is stopped)
//   lost/none dark: no signal; the label says when the last reading was
// One gateway per bay (the shed's phone link to the cluster): green when the link is up, amber and
// steady amber while it is down and readings wait in the outbox. Blower outlets show airflow while running.
// Nothing here invents a reading: every state comes from /api/state.
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Machine, Shape } from "../api";
import { isRunning } from "../theme";
import { SHED, shedCenter } from "./layout";

/** Where the sensor sits on each shape (on the motor's terminal box or housing). */
const MOUNT: Record<Shape, [number, number, number]> = {
  pump: [-0.3, 0.7, 0.0],
  motor: [-0.38, 0.64, 0.0],
  loom: [-1.0, 0.42, 0.36],
  mill: [0.82, 0.39, -0.05],
};
const GREEN = new THREE.Color("#46C17E"),
  DIM = new THREE.Color("#1F5A3A"),
  OFF = new THREE.Color("#2E2B28"),
  AMBER = new THREE.Color("#E3A23B");
const AIR = 4; // airflow streaks per blower

export function Sensors({
  machines,
  factories,
  pos,
  linkUp,
  reduced,
}: {
  machines: Machine[];
  factories: Factory[];
  pos: Record<string, THREE.Vector3>;
  linkUp: boolean;
  reduced: boolean;
}) {
  const body = useRef<THREE.InstancedMesh>(null);
  const led = useRef<THREE.InstancedMesh>(null);
  const gw = useRef<THREE.InstancedMesh>(null);
  const gwLed = useRef<THREE.InstancedMesh>(null);
  const air = useRef<THREE.InstancedMesh>(null);
  const n = machines.length;
  const nf = factories.length;
  const blowers = machines.filter((m) => m.shape === "motor" && pos[m.id]);

  const box = useMemo(() => new THREE.BoxGeometry(1, 1, 1), []);
  const dot = useMemo(() => new THREE.SphereGeometry(0.5, 10, 8), []);
  const bodyMat = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#1F1D1B", roughness: 0.4, metalness: 0.5 }),
    [],
  );
  const ledMat = useMemo(() => new THREE.MeshBasicMaterial({ toneMapped: false }), []);
  const airGeo = useMemo(() => {
    const g = new THREE.PlaneGeometry(1, 1);
    g.setAttribute(
      "aAlpha",
      new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, blowers.length * AIR)), 1),
    );
    return g;
  }, [blowers.length]);
  const airMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: `attribute float aAlpha; varying float vA; varying vec2 vUv;
          void main(){ vA = aAlpha; vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position,1.0); }`,
        fragmentShader: `varying float vA; varying vec2 vUv;
          void main(){ vec2 p = vUv * 2.0 - 1.0;                  // a soft wisp, no edges
            float a = vA * 0.16 * exp(-4.0 * dot(p, p)) * (1.0 - smoothstep(0.7, 1.0, length(p)));
            if (a < 0.003) discard;
            gl_FragColor = vec4(0.80, 0.74, 0.65, a);
            #include <colorspace_fragment>
          }`,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    [],
  );

  useEffect(
    () => () => [box, dot, bodyMat, ledMat, airGeo, airMat].forEach((o) => o.dispose()),
    [box, dot, bodyMat, ledMat, airGeo, airMat],
  );
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const q = useMemo(() => new THREE.Quaternion(), []);
  const v = useMemo(() => new THREE.Vector3(), []);
  const s = useMemo(() => new THREE.Vector3(), []);
  const c = useMemo(() => new THREE.Color(), []);

  // the nodes and gateways stand still: placed once, not every frame
  useLayoutEffect(() => {
    const b = body.current,
      l = led.current,
      g = gw.current,
      gl = gwLed.current;
    if (!b || !l || !g || !gl) return;
    q.identity();
    machines.forEach((m, i) => {
      const p = pos[m.id];
      if (!p) return;
      const [mx, my, mz] = MOUNT[m.shape];
      b.setMatrixAt(i, tmp.compose(v.set(p.x + mx, p.y + my, p.z + mz), q, s.set(0.1, 0.05, 0.07)));
      l.setMatrixAt(
        i,
        tmp.compose(v.set(p.x + mx, p.y + my + 0.035, p.z + mz + 0.02), q, s.set(0.035, 0.035, 0.035)),
      );
    });
    factories.forEach((_, fi) => {
      const ctr = shedCenter(fi, nf);
      const x = ctr.x - SHED.w / 2 + 0.25,
        z = ctr.z + SHED.d / 2 - 0.12;
      g.setMatrixAt(fi, tmp.compose(v.set(x, 0.75, z), q, s.set(0.32, 0.42, 0.12)));
      gl.setMatrixAt(fi, tmp.compose(v.set(x + 0.08, 0.88, z + 0.07), q, s.set(0.045, 0.045, 0.045)));
    });
    for (const m of [b, l, g, gl]) m.instanceMatrix.needsUpdate = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pos, n, nf]);
  // the lights change only when the state does: steady, no flash on a reading (the owner asked for no blinking)
  const lights = machines.map((m) => m.operating?.sensor ?? (m.latest ? "live" : "none")).join();
  useLayoutEffect(() => {
    const l = led.current,
      gl = gwLed.current;
    if (!l || !gl) return;
    lights
      .split(",")
      .forEach((st, i) =>
        l.setColorAt(i, st === "live" ? c.copy(GREEN).multiplyScalar(0.7) : st === "stale" ? DIM : OFF),
      );
    for (let fi = 0; fi < nf; fi++) gl.setColorAt(fi, linkUp ? GREEN : AMBER);
    if (l.instanceColor) l.instanceColor.needsUpdate = true;
    if (gl.instanceColor) gl.instanceColor.needsUpdate = true;
  }, [lights, linkUp, nf, c]);

  useFrame(({ clock, camera }) => {
    const a = air.current;
    if (!a) return;
    a.visible = !reduced;
    if (reduced) return;
    const t = clock.elapsedTime;
    const al = airGeo.getAttribute("aAlpha") as THREE.InstancedBufferAttribute;
    q.copy(camera.quaternion); // streaks face the camera
    blowers.forEach((m, bi) => {
      const p = pos[m.id];
      const on = isRunning(m) && m.operating?.sensor !== "lost" ? 1 : 0;
      for (let j = 0; j < AIR; j++) {
        const ph = (t * 0.9 + j / AIR + bi * 0.13) % 1;
        // out of the louvres at the front of the duct
        v.set(p.x + 0.3 + (j - 1.5) * 0.06, p.y + 1.6 + (j % 2) * 0.12 + ph * 0.3, p.z + 0.2 + ph * 0.45);
        a.setMatrixAt(bi * AIR + j, tmp.compose(v, q, s.set(0.12 + 0.16 * ph, 0.1 + 0.12 * ph, 1)));
        al.setX(bi * AIR + j, on * (1 - ph) * ph * 4);
      }
    });
    a.count = blowers.length * AIR;
    a.instanceMatrix.needsUpdate = true;
    al.needsUpdate = true;
  });

  return (
    <group>
      <instancedMesh ref={body} args={[box, bodyMat, Math.max(1, n)]} castShadow frustumCulled={false} />
      <instancedMesh ref={led} args={[dot, ledMat, Math.max(1, n)]} frustumCulled={false} />
      <instancedMesh ref={gw} args={[box, bodyMat, Math.max(1, nf)]} castShadow frustumCulled={false} />
      <instancedMesh ref={gwLed} args={[dot, ledMat, Math.max(1, nf)]} frustumCulled={false} />
      <instancedMesh
        ref={air}
        args={[airGeo, airMat, Math.max(1, blowers.length * AIR)]}
        frustumCulled={false}
        renderOrder={4}
      />
    </group>
  );
}
