// Air in the sheds, for depth only (no data): faint, still cones of light under each high-bay lamp. Additive
// and very dim, so they never hide a machine or a label. (The drifting dust went: it twinkled.)
import { memo, useMemo } from "react";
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

export const Atmosphere = memo(function Atmosphere({ n, show }: { n: number; show: boolean }) {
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
  return (
    <group visible={show}>
      <instancedMesh
        args={[coneGeo, coneMat, cones.length]}
        frustumCulled={false}
        renderOrder={2}
        ref={(m) => {
          if (!m) return;
          // light is not solid: left in the alert outline's depth picture, the cones wiped the outline off a machine
          m.onBeforeRender = (_r, _s, _c, _g, mat) => {
            m.count = mat === coneMat ? cones.length : 0;
          };
          cones.forEach((mt, i) => m.setMatrixAt(i, mt));
          m.instanceMatrix.needsUpdate = true;
        }}
      />
    </group>
  );
});
