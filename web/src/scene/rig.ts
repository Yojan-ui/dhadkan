// The floor's motion, worked out on the graphics card. Every drawn piece is an instance that carries what it
// does (slides, turns, swings, opens with the airflow...) and which machine it belongs to; each frame the page
// sends only a few numbers per machine (its shake, motor angle, stroke, speed, live score) and the vertex
// shader puts every piece in its place. So a machine can have many moving parts and still cost the page the
// same. Nothing in here is a measurement: speeds are the ASSUMED nameplate speed slowed down to read on
// screen, and the shake, belt flutter and dials follow the live anomaly score.
import * as THREE from "three";

export type Axis = "x" | "y" | "z";
export type V3 = [number, number, number];

/**
 * What a piece does while its machine runs.
 *  slide  back and forth along `axis` by `amp` metres
 *  spin   turns about `axis` through `at`, `rate` times the motor's speed
 *  swing  rocks about `axis` through `at` by `amp` radians
 *  vane   turned open by `amp` radians when the machine is up to speed (a gravity damper in the airflow)
 *  needle turned by `amp` radians per 1.0 of live score against the machine's own alarm level
 *  roof   an overhead beam: folds away when the camera goes inside a shed
 *  flow   as thick as the machine is fast (flour from the spout)
 * `rate` is kept in hundredths, so that every motion lands on a whole turn when the angles wrap.
 */
export interface Motion {
  k: "slide" | "spin" | "swing" | "vane" | "needle" | "roof" | "flow";
  axis?: Axis;
  at?: V3;
  amp?: number;
  ph?: number;
  rate?: number;
}
export const KIND: Record<Motion["k"], number> = {
  slide: 1,
  spin: 2,
  swing: 3,
  vane: 4,
  needle: 5,
  roof: 6,
  flow: 7,
};
/** Angles wrap here: 100 whole turns, a whole number of turns for any rate given in hundredths. */
export const WRAP = Math.PI * 200;
export const hundredths = (v: number) => Math.round(v * 100) / 100;

export const VIS_SPEED = 0.025; // on-screen turn rate = nameplate rpm x this (1440 rpm -> 3.8 rad/s)
/** A long pause (the tab was in the background) must not fling everything forward on the first frame back. */
export const MAX_DT = 0.05;

/** The few numbers per machine that drive every one of its pieces. */
export class Rig {
  readonly size: number;
  /** shake and entrance offset (m), heat of its bearings */
  readonly pos: Float32Array;
  /** motor angle, stroke phase (rad), speed 0..1, belt travel in marks 0..1 */
  readonly run: Float32Array;
  /** live score for the dial, shake size (m), belt flutter (m), highlight 0..1 */
  readonly sig: Float32Array;
  readonly uniforms: Record<string, { value: unknown }>;
  readonly roof = { value: 1 };
  readonly time = { value: 0 };
  /** the machines have come up out of the floor (once a visit) */
  entered = false;
  constructor(slots: number) {
    this.size = Math.max(16, Math.ceil(slots / 16) * 16); // a few machines more must not rebuild the shaders
    this.pos = new Float32Array(this.size * 4);
    this.run = new Float32Array(this.size * 4);
    this.sig = new Float32Array(this.size * 4);
    this.uniforms = {
      uRigPos: { value: this.pos },
      uRigRun: { value: this.run },
      uRigSig: { value: this.sig },
      uRoof: this.roof,
      uRigTime: this.time,
    };
  }
  /** Turn slot i on by dt at motor speed w (rad/s, already eased) and stroke speed ws. */
  turn(i: number, dt: number, w: number, ws: number, marks = 0) {
    const r = this.run,
      k = i * 4;
    r[k] = (r[k] + w * dt) % WRAP;
    r[k + 1] = (r[k + 1] + ws * dt) % WRAP;
    r[k + 3] = (r[k + 3] + marks * dt) % 1;
  }
}

/** Uniforms every rigged shader needs, and the lookup by slot. */
export const rigPars = (size: number) => /* glsl */ `
uniform vec4 uRigPos[${size}]; uniform vec4 uRigRun[${size}]; uniform vec4 uRigSig[${size}];
uniform float uRoof; uniform float uRigTime;`;

const POSE = /* glsl */ `
attribute vec4 aPivot;   // the point it turns about, and its machine's slot
attribute vec4 aMotion;  // kind, amplitude, phase, rate
attribute vec3 aAxis;
mat4 dkIM; vec3 dkRest; vec4 dkSig; float dkHeat;
mat3 dkTurn(vec3 k, float a) {
  float c = cos(a), s = sin(a), d = 1.0 - c;
  return mat3(c + k.x * k.x * d, k.y * k.x * d + k.z * s, k.z * k.x * d - k.y * s,
              k.x * k.y * d - k.z * s, c + k.y * k.y * d, k.z * k.y * d + k.x * s,
              k.x * k.z * d + k.y * s, k.y * k.z * d - k.x * s, c + k.z * k.z * d);
}
void dkPose() {
  int slot = int(aPivot.w + 0.5);
  vec4 where = uRigPos[slot], run = uRigRun[slot];
  dkSig = uRigSig[slot];
  dkHeat = where.w;
  dkIM = instanceMatrix;
  dkRest = (instanceMatrix * vec4(position, 1.0)).xyz;   // surface grime sticks to the part, not to the air
  float kind = aMotion.x;
  if (kind > 0.5 && kind < 1.5) dkIM[3].xyz += aAxis * aMotion.y * sin(run.y * aMotion.w + aMotion.z);
  else if (kind > 1.5 && kind < 5.5) {
    float a = aMotion.z + (kind < 2.5 ? run.x * aMotion.w
                         : kind < 3.5 ? aMotion.y * sin(run.y * aMotion.w + aMotion.z) - aMotion.z
                         : kind < 4.5 ? aMotion.y * run.z
                         : aMotion.y * dkSig.x);
    mat3 r = dkTurn(aAxis, a);
    dkIM = mat4(vec4(r * dkIM[0].xyz, 0.0), vec4(r * dkIM[1].xyz, 0.0), vec4(r * dkIM[2].xyz, 0.0),
                vec4(aPivot.xyz + r * (dkIM[3].xyz - aPivot.xyz), 1.0));
  } else if (kind > 5.5) {
    float s = max(0.0001, kind < 6.5 ? uRoof : run.z);
    dkIM[0] *= s; dkIM[2] *= s;
    if (kind < 6.5) dkIM[1] *= s;
  }
  dkIM[3].xyz += where.xyz;
}
#define instanceMatrix dkIM
`;

/** Give an instanced material the rig: its pieces move by their own attributes and their machine's numbers. */
export function rigged<T extends THREE.Material>(mat: T, rig: Rig): T {
  const before = mat.onBeforeCompile.bind(mat);
  const key = mat.customProgramCacheKey();
  mat.onBeforeCompile = (sh, r) => {
    before(sh, r);
    Object.assign(sh.uniforms, rig.uniforms);
    sh.vertexShader =
      "#define DK_RIG\n" +
      sh.vertexShader.replace("void main() {", `${rigPars(rig.size)}\n${POSE}\nvoid main() {\ndkPose();`);
  };
  mat.customProgramCacheKey = () => `rig${rig.size}-${key}`;
  return mat;
}

const AXES: Record<Axis, V3> = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
/** Write one piece's motion into the per-instance attributes. `base` = where its machine stands. */
export function writeMotion(
  i: number,
  slot: number,
  m: Motion | undefined,
  base: THREE.Vector3,
  pivot: THREE.InstancedBufferAttribute,
  motion: THREE.InstancedBufferAttribute,
  axis: THREE.InstancedBufferAttribute,
) {
  const at = m?.at ?? [0, 0, 0];
  pivot.setXYZW(i, base.x + at[0], base.y + at[1], base.z + at[2], slot);
  motion.setXYZW(i, m ? KIND[m.k] : 0, m?.amp ?? 0, m?.ph ?? 0, hundredths(m?.rate ?? 1));
  axis.setXYZ(i, ...AXES[m?.axis ?? "y"]);
}

const _r = new THREE.Quaternion();
const _a = new THREE.Vector3();
const _o = new THREE.Vector3();
/**
 * The same motion for the close-up, which draws one mesh per piece: moves `pos` and `quat` (the piece at rest)
 * to where it is now. `run` = what the shader reads for this machine.
 */
export function pose(
  m: Motion,
  run: { angle: number; stroke: number; speed: number; score: number },
  pos: THREE.Vector3,
  quat: THREE.Quaternion,
) {
  const rate = hundredths(m.rate ?? 1),
    amp = m.amp ?? 0,
    ph = m.ph ?? 0;
  const ax = _a.fromArray(AXES[m.axis ?? "y"]);
  if (m.k === "slide") {
    pos.addScaledVector(ax, amp * Math.sin(run.stroke * rate + ph));
    return;
  }
  const a =
    m.k === "spin"
      ? run.angle * rate + ph
      : m.k === "swing"
        ? amp * Math.sin(run.stroke * rate + ph)
        : m.k === "vane"
          ? ph + amp * run.speed
          : m.k === "needle"
            ? ph + amp * run.score
            : null;
  if (a === null) return;
  _r.setFromAxisAngle(ax, a);
  _o.fromArray(m.at ?? [0, 0, 0]);
  pos.sub(_o).applyQuaternion(_r).add(_o);
  quat.premultiply(_r);
}

/** Which slot of the rig a thing uses. A machine's control station and its shed have slots of their own: they
 * stand on the floor beside it, so they carry its live score or the conveyor's speed but not its shake. */
export const slots = (nMachines: number, nFactories: number) => ({
  machine: (i: number) => i,
  shed: (f: number) => nMachines + f,
  station: (i: number) => nMachines + nFactories + i,
  line: (f: number) => 2 * nMachines + nFactories + f,
  count: 2 * nMachines + 2 * nFactories,
});

/** One piece to draw: where it rests, what it looks like, and what it does. */
export interface Item {
  m: THREE.Matrix4;
  color: THREE.Color;
  /** roughness, metalness */
  surf: [number, number];
  slot: number;
  /** the point its motion is measured from (its machine's place on the floor) */
  base?: THREE.Vector3;
  mo?: Motion;
  /** a bearing housing: glows when the machine runs hot past its alarm level */
  heat?: boolean;
}

const ZERO = new THREE.Vector3();
/** One instanced mesh for all items of one geometry. Its matrices are written once: the shader does the moving. */
export function rigMesh(
  geo: THREE.BufferGeometry,
  items: Item[],
  mat: THREE.Material,
  depth: THREE.Material | null,
): THREE.InstancedMesh {
  const n = items.length;
  const g = geo.clone();
  const attr = (size: number) => new THREE.InstancedBufferAttribute(new Float32Array(n * size), size);
  const surf = attr(3),
    pivot = attr(4),
    motion = attr(4),
    axis = attr(3);
  const mesh = new THREE.InstancedMesh(g, mat, n);
  items.forEach((it, i) => {
    mesh.setMatrixAt(i, it.m);
    mesh.setColorAt(i, it.color);
    surf.setXYZ(i, it.surf[0], it.surf[1], it.heat ? 1 : 0);
    writeMotion(i, it.slot, it.mo, it.base ?? ZERO, pivot, motion, axis);
  });
  g.setAttribute("aSurf", surf);
  g.setAttribute("aPivot", pivot);
  g.setAttribute("aMotion", motion);
  g.setAttribute("aAxis", axis);
  mesh.castShadow = depth !== null;
  mesh.receiveShadow = true;
  mesh.frustumCulled = false; // the estate is always in view, and moving pieces leave their resting bounds
  if (depth) mesh.customDepthMaterial = depth;
  return mesh;
}
export function disposeMesh(m: THREE.InstancedMesh) {
  m.geometry.dispose();
  m.dispose();
}
