// Status rings under every machine (green normal, amber watch, orange alert, dashed grey offline, blue-grey
// learning; the filled arc = how close to its own alarm level). Steady: no ripples or flashes. One instanced
// mesh with a small shader.
import { useLayoutEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Machine } from "../api";
import { TWIN_HEX, fill, twinState, type Twin } from "../theme";
import { MAX_DT } from "./rig";

const RING_VS = /* glsl */ `
attribute float aFill; attribute vec3 aColor; attribute float aState;
varying vec2 vUv; varying float vFill; varying vec3 vColor; varying float vState;
void main() {
  vUv = uv; vFill = aFill; vColor = aColor; vState = aState;
  gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
}`;
// aState: 0 normal, 1 watch, 2 alert, 3 offline, 4 learning
const RING_FS = /* glsl */ `
varying vec2 vUv; varying float vFill; varying vec3 vColor; varying float vState;
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  float r = length(p);
  float ang = fract(atan(p.x, p.y) / 6.2831853 + 1.0);           // 0 at the far side, clockwise
  bool watch = vState > 0.5 && vState < 1.5, alert = vState > 1.5 && vState < 2.5;
  bool offline = vState > 2.5 && vState < 3.5;
  float px = max(fwidth(r), 0.004);                               // edges as soft as one pixel, near or far
  float band = smoothstep(0.50 - px, 0.50 + px, r) * (1.0 - smoothstep(0.60 - px, 0.60 + px, r));
  float base = offline ? 0.32 : vState > 3.5 ? 0.30 : watch ? 0.55 : alert ? 0.8 : 0.34;
  if (offline) band *= step(0.45, fract(ang * 28.0));               // dashed: no signal or stopped
  float a = band * base;
  // the part of the ring filled by risk (watch / alert only) is brighter
  float on = (watch || alert) ? step(ang, vFill) * step(0.001, vFill) : 0.0;
  vec3 col = mix(vColor, vColor * 1.35, on);
  a = max(a, band * on);
  // a scale round the ring, 20 marks to a full turn, seen close up; it fades out before it could shimmer
  float arc = abs(fract(ang * 20.0 + 0.5) - 0.5) / 20.0 * 6.2831853 * r;    // distance to the nearest mark
  float major = 1.0 - step(0.5, mod(floor(ang * 20.0 + 0.5), 5.0));
  float mark = (1.0 - smoothstep(0.004, 0.004 + px, arc)) * smoothstep(0.625 - px, 0.625 + px, r)
             * (1.0 - smoothstep(mix(0.65, 0.68, major) - px, mix(0.65, 0.68, major) + px, r));
  a = max(a, mark * 0.6 * (offline ? 0.5 : 1.0) * (1.0 - smoothstep(0.006, 0.014, px)));
  // soft inner glow, kept low
  float glow = exp(-pow((r - 0.55) / 0.09, 2.0)) * (alert ? 0.30 : watch ? 0.16 : offline ? 0.0 : 0.07);
  a = max(a, glow * (1.0 - band));
  if (a < 0.01) discard;
  gl_FragColor = vec4(col, a);
  #include <colorspace_fragment>
}`;

const STATE_CODE: Record<Twin, number> = { normal: 0, watch: 1, alert: 2, offline: 3, learning: 4 };
const RING = Object.fromEntries(
  (Object.keys(STATE_CODE) as Twin[]).map((k) => [k, new THREE.Color(TWIN_HEX[k])]),
) as Record<Twin, THREE.Color>;

export function Rings({
  machines,
  pos,
  reduced,
  lite,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
  lite: boolean;
}) {
  const ring = useRef<THREE.InstancedMesh>(null);
  const n = machines.length;
  const shown = useRef<number[]>([]);

  const ringGeo = useMemo(() => {
    const g = new THREE.PlaneGeometry(2.6, 2.6);
    g.rotateX(-Math.PI / 2);
    g.setAttribute("aFill", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    g.setAttribute("aColor", new THREE.InstancedBufferAttribute(new Float32Array(n * 3), 3));
    g.setAttribute("aState", new THREE.InstancedBufferAttribute(new Float32Array(n), 1));
    return g;
  }, [n]);
  const ringMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: RING_VS,
        fragmentShader: RING_FS,
        transparent: true,
        depthWrite: false,
        polygonOffset: true,
        polygonOffsetFactor: -2,
      }),
    [],
  );
  useLayoutEffect(() => {
    const m = ring.current;
    if (!m) return;
    const ca = ringGeo.getAttribute("aColor") as THREE.InstancedBufferAttribute;
    const sa = ringGeo.getAttribute("aState") as THREE.InstancedBufferAttribute;
    const m4 = new THREE.Matrix4();
    // the legend's colours; a little brighter where the tone mapping takes some back (phones have none).
    // Not the alert ring: brighter would bloom its orange into the watch ring's amber
    const lift = lite ? 1 : 1.4;
    machines.forEach((mc, i) => {
      const p = pos[mc.id];
      m.setMatrixAt(i, m4.makeTranslation(p?.x ?? 0, 0.125, p?.z ?? 0));
      const st = twinState(mc);
      const c = RING[st];
      const k = st === "alert" ? 1 : lift;
      ca.setXYZ(i, c.r * k, c.g * k, c.b * k);
      sa.setX(i, STATE_CODE[st]);
    });
    m.instanceMatrix.needsUpdate = ca.needsUpdate = sa.needsUpdate = true;
  }, [machines, pos, ringGeo, lite]);

  useLayoutEffect(() => {
    shown.current = []; // a new set of rings starts from its own readings
  }, [ringGeo]);

  // only the filled arc (risk, on watch and alert) moves, and only until it has settled
  useFrame((_, raw) => {
    const fa = ringGeo.getAttribute("aFill") as THREE.InstancedBufferAttribute;
    const k = reduced ? 1 : 1 - Math.exp(-Math.min(raw, MAX_DT) * 10); // ~95% of the way in 300 ms
    let moved = false;
    for (let i = 0; i < n; i++) {
      const st = twinState(machines[i]);
      const target = st === "watch" || st === "alert" ? fill(machines[i]) : -1;
      const was = shown.current[i] ?? -2;
      const now =
        target < 0 || was < 0 || Math.abs(target - was) < 0.0005 ? target : was + (target - was) * k;
      if (now === was) continue;
      shown.current[i] = now;
      fa.setX(i, now);
      moved = true;
    }
    if (moved) fa.needsUpdate = true;
  });

  return (
    <group>
      <instancedMesh ref={ring} args={[ringGeo, ringMat, n]} frustumCulled={false} renderOrder={2} />
    </group>
  );
}
