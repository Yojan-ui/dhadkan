// Air in the sheds, for depth only (no data): faint cones of light under each high-bay lamp and dust
// drifting slowly through them. Both are additive and very dim, so they never hide a machine or a label.
import { useMemo } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { SHED, shedCenter } from "./layout";

const CONE_VS = /* glsl */ `
varying float vH; varying vec3 vN; varying vec3 vV;
void main() {
  vH = position.y + 0.5;
  vec4 mv = modelViewMatrix * instanceMatrix * vec4(position, 1.0);
  vN = normalize(normalMatrix * mat3(instanceMatrix) * normal);
  vV = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;
const CONE_FS = /* glsl */ `
uniform float uOpacity;
varying float vH; varying vec3 vN; varying vec3 vV;
void main() {
  float edge = pow(abs(dot(normalize(vN), normalize(vV))), 1.6);   // brighter through the middle of the cone
  float a = uOpacity * edge * smoothstep(0.0, 0.9, vH) * (0.35 + 0.65 * vH);
  gl_FragColor = vec4(vec3(1.0, 0.86, 0.66) * a, 1.0);
}`;

const DUST_VS = /* glsl */ `
uniform float uTime; uniform float uPx;
attribute float aSeed;
varying float vA;
void main() {
  vec3 p = position;
  float t = uTime * 0.05 + aSeed * 31.0;
  p.x += sin(t * 1.3 + aSeed * 7.0) * 0.25;
  p.z += cos(t * 1.1 + aSeed * 5.0) * 0.25;
  p.y = 0.2 + mod(p.y + uTime * 0.02 * (0.5 + aSeed), 2.1);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_PointSize = uPx * (0.6 + aSeed) / -mv.z;
  vA = 0.5 + 0.5 * sin(uTime * 0.7 + aSeed * 40.0);
  gl_Position = projectionMatrix * mv;
}`;
const DUST_FS = /* glsl */ `
varying float vA;
void main() {
  vec2 c = gl_PointCoord - 0.5;
  float d = smoothstep(0.5, 0.0, length(c));
  gl_FragColor = vec4(vec3(1.0, 0.85, 0.62) * d * vA * 0.5, 1.0);
}`;

export function Atmosphere({ n, reduced, show }: { n: number; reduced: boolean; show: boolean }) {
  const cones = useMemo(() => {
    const out: THREE.Matrix4[] = [];
    const h = SHED.roof - 0.55;
    for (let i = 0; i < n; i++) {
      const c = shedCenter(i, n);
      for (const x of [-SHED.w / 4, SHED.w / 4])
        for (const z of [-0.7, 1.1])
          out.push(
            new THREE.Matrix4().compose(
              new THREE.Vector3(c.x + x, 0.12 + h / 2, c.z + z),
              new THREE.Quaternion(),
              new THREE.Vector3(1, h, 1),
            ),
          );
    }
    return out;
  }, [n]);
  const coneGeo = useMemo(() => new THREE.CylinderGeometry(0.16, 1.05, 1, 32, 1, true), []);
  const coneMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: CONE_VS,
        fragmentShader: CONE_FS,
        uniforms: { uOpacity: { value: 0.07 } },
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      }),
    [],
  );
  const dust = useMemo(() => {
    const per = 140;
    const p = new Float32Array(n * per * 3);
    const seed = new Float32Array(n * per);
    let k = 0;
    for (let i = 0; i < n; i++) {
      const c = shedCenter(i, n);
      for (let j = 0; j < per; j++, k++) {
        const r = (a: number) => Math.abs(Math.sin(k * 12.9898 + a * 78.233) * 43758.5453) % 1;
        p[k * 3] = c.x + (r(1) - 0.5) * (SHED.w - 0.6);
        p[k * 3 + 1] = r(2) * 2.1;
        p[k * 3 + 2] = c.z + (r(3) - 0.5) * (SHED.d - 0.6);
        seed[k] = r(4);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(p, 3));
    g.setAttribute("aSeed", new THREE.BufferAttribute(seed, 1));
    return g;
  }, [n]);
  const dustMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: DUST_VS,
        fragmentShader: DUST_FS,
        uniforms: { uTime: { value: 0 }, uPx: { value: 26 * Math.min(2, window.devicePixelRatio || 1) } },
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    [],
  );
  useFrame(({ clock }) => {
    if (!reduced) dustMat.uniforms.uTime.value = clock.elapsedTime;
  });
  return (
    <group visible={show}>
      <instancedMesh
        args={[coneGeo, coneMat, cones.length]}
        frustumCulled={false}
        renderOrder={2}
        ref={(m) => {
          if (!m) return;
          cones.forEach((mt, i) => m.setMatrixAt(i, mt));
          m.instanceMatrix.needsUpdate = true;
        }}
      />
      <points args={[dust, dustMat]} frustumCulled={false} renderOrder={3} />
    </group>
  );
}
