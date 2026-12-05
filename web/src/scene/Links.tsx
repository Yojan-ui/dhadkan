// The plant's links (data/sim/plant.json, a SIMULATED layout) drawn as cables, pipes and lines on the floor:
//   power     panels to machines along the cable tray (and the transformer to the panels)
//   air       compressor to the machines that use air, at head height
//   water     tank / sump to the pumps, along the floor
//   material  upstream -> downstream (shown only when Connections is on)
// Dashes move along a link only while its source is running (a machine reported running and not in a power
// cut; a utility unless its shed is in a power cut). With Connections on, the links draw over everything,
// a selected machine's links stand out and the rest dim, and a cascade runs as an amber ripple along the
// material links, edge after edge. One merged mesh, one shader; per-link state lives in uniform arrays.
import { useEffect, useMemo } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { EdgeKind, Factory, Machine, Plant } from "../api";
import { TWIN_HEX, isRunning } from "../theme";
import { useKeyed } from "./fx";
import { SHED, TOP } from "./layout";
import type { UtilSpot } from "./Utilities";
import { utilityPort } from "./Utilities";

const MAX = 96;
const KIND_I: Record<EdgeKind, number> = { power: 0, air: 1, water: 2, material: 3 };
const RADIUS: Record<EdgeKind, number> = { power: 0.016, air: 0.016, water: 0.032, material: 0.03 };
const HEIGHT: Record<EdgeKind, number> = { power: SHED.roof - 0.72, air: 2.15, water: 0.2, material: 0.82 };
export const STEP_S = 1.4; // a cascade ripple takes this long per link

export interface LinkSpec {
  i: number;
  from: string;
  to: string;
  kind: EdgeKind;
  factory: string;
  fi: number;
  len: number;
  mid: THREE.Vector3; // for a label
}
export interface Cascade {
  from: string;
  t0: number; // performance.now() / 1000 when it started
  depth: Record<string, number>; // node id -> depth (1 = first stopped)
}

function machinePort(m: Machine, p: THREE.Vector3, kind: EdgeKind) {
  if (kind === "water") return new THREE.Vector3(p.x + (m.shape === "pump" ? 0.95 : 0.4), 0.38, p.z);
  if (kind === "material") return new THREE.Vector3(p.x, 0.6, p.z);
  if (kind === "air") return new THREE.Vector3(p.x + 0.2, TOP[m.shape] * 0.75, p.z);
  return new THREE.Vector3(p.x - 0.3, TOP[m.shape] * 0.6, p.z); // the motor's terminal box
}

/** Orthogonal route at the kind's height (offset a little per link so parallel runs do not merge). */
function route(a: THREE.Vector3, b: THREE.Vector3, kind: EdgeKind, lane: number) {
  if (kind === "material") {
    const y = HEIGHT.material + lane * 0.05;
    return [a, new THREE.Vector3(a.x, y, a.z), new THREE.Vector3(b.x, y, b.z), b];
  }
  const y = HEIGHT[kind] + (kind === "water" ? 0 : lane * 0.045);
  const off = kind === "water" ? lane * 0.07 : 0;
  return [
    a,
    new THREE.Vector3(a.x, y, a.z),
    new THREE.Vector3(b.x + off, y, a.z),
    new THREE.Vector3(b.x + off, y, b.z),
    b,
  ];
}

const VS = /* glsl */ `
attribute float aDist; attribute float aEdge; attribute float aKind; attribute float aLen;
varying float vDist; varying float vEdge; varying float vKind; varying float vLen;
#include <fog_pars_vertex>
void main() {
  vDist = aDist; vEdge = aEdge; vKind = aKind; vLen = aLen;
  vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mvPosition;
  #include <fog_vertex>
}`;
const FS = /* glsl */ `
uniform float uTime; uniform float uConn; uniform vec3 uCol[4]; uniform vec3 uAmber;
uniform float uRun[${MAX}]; uniform float uHi[${MAX}]; uniform float uRip[${MAX}];
varying float vDist; varying float vEdge; varying float vKind; varying float vLen;
#include <fog_pars_fragment>
void main() {
  int e = int(vEdge + 0.5); int k = int(vKind + 0.5);
  vec3 col = uCol[k];
  float run = uRun[e];
  float speed = k == 0 ? 1.4 : k == 2 ? 0.55 : 0.9;
  float dash = step(0.66, fract(vDist * 2.4 - uTime * speed * run));
  vec3 c = col * mix(0.2, 0.6, uConn) + col * dash * run * mix(0.22, 1.05, uConn);
  float a = 1.0;
  if (k == 0) a *= mix(1.0, 0.35 + 0.65 * step(0.45, fract(vDist * 5.0)), uConn); // power: a faint dashed line
  if (k == 3) a *= uConn;                                                          // material: Connections only
  c *= uHi[e];
  a *= mix(1.0, clamp(uHi[e], 0.25, 1.0), uConn);
  float rs = uRip[e];
  if (rs >= 0.0 && uTime >= rs) {                                                  // the cascade ripple
    float front = (uTime - rs) / ${STEP_S.toFixed(2)} * vLen;
    float behind = step(vDist, front);
    float edge = smoothstep(front - 0.6, front, vDist) * behind;
    c = mix(c, uAmber * 1.5, clamp(behind * 0.55 + edge, 0.0, 1.0));
    a = max(a, behind);
  }
  if (a < 0.02) discard;
  gl_FragColor = vec4(c, a);
  #include <fog_fragment>
}`;

export function useLinks(
  factories: Factory[],
  machines: Machine[],
  plant: Plant | undefined,
  pos: Record<string, THREE.Vector3>,
  spots: UtilSpot[],
) {
  // rebuilt only when the layout changes, not on every state update
  const key = `${machines.map((m) => m.id + m.shape).join()}|${Object.keys(pos).join()}|${spots.length}|${plant ? 1 : 0}|${factories.length}`;
  return useKeyed(key, () => {
    const specs: LinkSpec[] = [];
    const geos: THREE.BufferGeometry[] = [];
    if (!plant) return { specs, geo: null as THREE.BufferGeometry | null };
    const byId = Object.fromEntries(machines.map((m) => [m.id, m]));
    const util = Object.fromEntries(spots.map((s) => [s.id, s]));
    factories.forEach((f, fi) => {
      const lay = plant.factories[f.id];
      if (!lay) return;
      const lanes: Record<string, number> = {};
      for (const e of lay.edges) {
        if (specs.length >= MAX) break;
        if (e.kind === "power" && util[e.from]?.kind === "grid") continue; // the overhead line is drawn as wires
        const port = (id: string) =>
          byId[id] && pos[id]
            ? machinePort(byId[id], pos[id], e.kind)
            : util[id]
              ? utilityPort(util[id], e.kind)
              : null;
        const a = port(e.from),
          b = port(e.to);
        if (!a || !b) continue;
        const lane = (lanes[e.kind] = (lanes[e.kind] ?? -1) + 1) % 5;
        const pts = route(a, b, e.kind, lane).filter(
          (p, k, arr) => k === 0 || p.distanceTo(arr[k - 1]) > 1e-3,
        );
        if (pts.length < 2) continue;
        const path = new THREE.CurvePath<THREE.Vector3>();
        for (let k = 1; k < pts.length; k++) path.add(new THREE.LineCurve3(pts[k - 1], pts[k]));
        const len = path.getLength();
        const g = new THREE.TubeGeometry(
          path as unknown as THREE.Curve<THREE.Vector3>,
          Math.max(8, Math.ceil(len * 10)),
          RADIUS[e.kind],
          5,
          false,
        );
        const uv = g.getAttribute("uv");
        const n = uv.count;
        const dist = new Float32Array(n);
        for (let k = 0; k < n; k++) dist[k] = uv.getX(k) * len;
        g.setAttribute("aDist", new THREE.BufferAttribute(dist, 1));
        g.setAttribute("aEdge", new THREE.BufferAttribute(new Float32Array(n).fill(specs.length), 1));
        g.setAttribute("aKind", new THREE.BufferAttribute(new Float32Array(n).fill(KIND_I[e.kind]), 1));
        g.setAttribute("aLen", new THREE.BufferAttribute(new Float32Array(n).fill(len), 1));
        g.deleteAttribute("normal");
        g.deleteAttribute("uv");
        geos.push(g);
        specs.push({
          i: specs.length,
          from: e.from,
          to: e.to,
          kind: e.kind,
          factory: f.id,
          fi,
          len,
          mid: path.getPointAt(0.5),
        });
      }
    });
    const geo = geos.length ? mergeGeometries(geos, false) : null;
    geos.forEach((g) => g.dispose());
    return { specs, geo };
  });
}

export function Links({
  links,
  machines,
  cuts,
  connections,
  focus,
  cascade,
  reduced,
}: {
  links: ReturnType<typeof useLinks>;
  machines: Machine[];
  cuts: boolean[];
  connections: boolean;
  focus: string | null;
  cascade: Cascade | null;
  reduced: boolean;
}) {
  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: VS,
        fragmentShader: FS,
        transparent: true,
        fog: true,
        uniforms: THREE.UniformsUtils.merge([
          THREE.UniformsLib.fog,
          {
            uTime: { value: 0 },
            uConn: { value: 0 },
            uCol: {
              value: [
                new THREE.Color("#8C8F96"), // power
                new THREE.Color("#8FA7AE"), // air: cyan-grey
                new THREE.Color("#6F8898"), // water: blue-grey
                new THREE.Color("#A9A8A1"), // material: grey
              ],
            },
            uAmber: { value: new THREE.Color(TWIN_HEX.watch) },
            uRun: { value: new Array(MAX).fill(1) },
            uHi: { value: new Array(MAX).fill(1) },
            uRip: { value: new Array(MAX).fill(-1) },
          },
        ]),
      }),
    [],
  );
  useEffect(() => () => mat.dispose(), [mat]);
  useEffect(() => () => links.geo?.dispose(), [links.geo]);
  const byId = useMemo(() => Object.fromEntries(machines.map((m) => [m.id, m])), [machines]);

  useFrame((_, dt) => {
    const u = mat.uniforms;
    const now = performance.now() / 1000;
    u.uTime.value = reduced ? 0 : now;
    const want = connections ? 1 : 0;
    u.uConn.value += (want - u.uConn.value) * (reduced ? 1 : 1 - Math.exp(-dt * 6));
    mat.depthTest = !connections; // with Connections on, the links show through walls and machines
    const run = u.uRun.value as number[];
    const hi = u.uHi.value as number[];
    const rip = u.uRip.value as number[];
    for (const s of links.specs) {
      const m = byId[s.from];
      const stopped = cuts[s.fi] || (m ? !isRunning(m) : false);
      run[s.i] = stopped ? 0 : 1;
      const d = cascade && s.kind === "material" ? cascade.depth[s.to] : undefined;
      const onPath = d !== undefined && (s.from === cascade?.from || cascade?.depth[s.from] !== undefined);
      hi[s.i] = !connections || !focus ? 1 : onPath || s.from === focus || s.to === focus ? 1.5 : 0.22;
      rip[s.i] = onPath && cascade ? (reduced ? 0 : cascade.t0 + ((d as number) - 1) * STEP_S) : -1;
      if (onPath && reduced) u.uTime.value = 1e6; // no motion: the whole path shows at once
    }
  });

  if (!links.geo) return null;
  return <mesh geometry={links.geo} material={mat} renderOrder={connections ? 9 : 0} frustumCulled={false} />;
}
