// The sheds as cut-away factory buildings (scenery, no data): a steel portal frame with king-post trusses,
// purlins and a crane runway; a corrugated roof with skylight strips that turns to a ghost when the camera
// looks down into it; a full back wall, low side and front walls so the floor stays visible; the gate with its
// roller shutter rolled up; the factory's name board in English and the local script; an office cabin; floor
// markings (walkways, yellow bay lines); and warm high-bay lamps with soft pools of light on the floor.
// During a scheduled power cut (cluster.json power_cuts, on the factory clock) the shed's lamps go out.
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Plant } from "../api";
import { C } from "../theme";
import { SHED, shedCenter } from "./layout";
import { Static, UNIT_CYL, type Piece } from "./static";

const COL = {
  slab: "#222427",
  wall: "#2A2D31",
  girt: "#34383D",
  steel: "#474B52",
  truss: "#555A62",
  purlin: "#3E4248",
  crane: "#5A4E2C",
  walk: "#2B2E32",
  line: "#7A6826", // muted safety yellow
  bay: "#5E5326",
  cabin: "#33363B",
  cabinTrim: "#44484E",
  shutter: "#3A3D42",
};
const LAMPS: [number, number][] = [
  [-2.8, -1.45],
  [0, -1.45],
  [2.8, -1.45],
  [-2.8, 1.45],
  [0, 1.45],
  [2.8, 1.45],
];

function shedPieces(c: THREE.Vector3, plant: Plant | undefined, fid: string) {
  const { w, d, roof, rise } = SHED;
  const base: Piece[] = [];
  const over: Piece[] = [];
  const marks: Piece[] = [];
  const glow: Piece[] = [];
  const at = (x: number, y: number, z: number): [number, number, number] => [c.x + x, y, c.z + z];
  const b = (
    x: number,
    y: number,
    z: number,
    s: [number, number, number],
    col: string,
    r?: [number, number, number],
  ) => base.push({ p: at(x, y, z), s, c: col, r });
  const o = (
    x: number,
    y: number,
    z: number,
    s: [number, number, number],
    col: string,
    r?: [number, number, number],
  ) => over.push({ p: at(x, y, z), s, c: col, r });
  const mk = (x: number, z: number, sx: number, sz: number, col: string, ry = 0) =>
    marks.push({ p: at(x, 0.123, z), s: [sx, 0.004, sz], c: col, r: [0, ry, 0] });

  b(0, 0.06, 0, [w + 0.3, 0.12, d + 0.3], COL.slab);
  // walls: the back one full height with girts, the sides cut down, the front low with the gate in it
  b(0, roof / 2, -d / 2, [w, roof, 0.14], COL.wall);
  for (const y of [1.0, 2.0]) b(0, y, -d / 2 + 0.09, [w, 0.06, 0.04], COL.girt);
  b(-w / 2, 0.8, 0, [0.14, 1.6, d], COL.wall);
  b(w / 2, 0.45, 0, [0.14, 0.9, d], COL.wall);
  const [g0, g1] = plant?.shed.gate ?? [-0.9, 0.9];
  b((-w / 2 + g0) / 2, 0.32, d / 2, [g0 + w / 2, 0.64, 0.14], COL.wall);
  b((w / 2 + g1) / 2, 0.32, d / 2, [w / 2 - g1, 0.64, 0.14], COL.wall);
  // portal frames: columns on both long walls, rafters to the ridge, a tie beam and a king post
  const L = Math.hypot(d / 2, rise);
  const tilt = Math.atan2(rise, d / 2);
  for (const x of [-w / 2, -w / 4, 0, w / 4, w / 2]) {
    for (const z of [-d / 2, d / 2]) {
      if (z > 0 && x > g0 && x < g1) continue; // the gate
      b(x, roof / 2, z, [0.16, roof, 0.2], COL.steel);
    }
    o(x, roof + rise / 2, -d / 4, [0.12, 0.16, L], COL.truss, [-tilt, 0, 0]);
    o(x, roof + rise / 2, d / 4, [0.12, 0.16, L], COL.truss, [tilt, 0, 0]);
    o(x, roof, 0, [0.08, 0.08, d], COL.truss);
    o(x, roof + rise / 2, 0, [0.07, rise, 0.07], COL.truss);
    for (const sgn of [-1, 1]) {
      const lz = (sgn * d) / 4,
        ln = Math.hypot(d / 4, rise / 2);
      o(x, roof + rise / 4, lz / 2, [0.05, 0.05, ln], COL.truss, [sgn * Math.atan2(rise / 2, d / 4), 0, 0]);
    }
  }
  for (const x of [g0 - 0.08, g1 + 0.08]) b(x, roof / 2, d / 2, [0.16, roof, 0.2], COL.steel); // gate posts
  o(0, roof - 0.18, d / 2 + 0.05, [g1 - g0 + 0.5, 0.36, 0.4], COL.shutter); // roller shutter drum, rolled up
  o(0, roof - 0.44, d / 2 + 0.1, [g1 - g0, 0.16, 0.05], COL.girt); // the shutter's bottom slats
  for (const z of [-d / 2, d / 2]) o(0, roof, z, [w + 0.2, 0.14, 0.14], COL.truss); // eave beams
  for (let k = 1; k <= 4; k++) {
    const f = k / 4;
    for (const sgn of [-1, 1])
      o(0, roof + rise * f + 0.09, sgn * (d / 2) * (1 - f), [w + 0.2, 0.06, 0.07], COL.purlin);
  }
  o(0, roof + 0.45, d / 2 + 0.12, [w + 0.25, 0.8, 0.06], COL.girt); // front fascia, under the name board
  // crane runway with the crane parked at the end of the bay, and the cable tray along the back wall
  const rail = roof - 0.36;
  for (const z of [-d / 2 + 0.2, d / 2 - 0.2]) o(0, rail, z, [w - 0.2, 0.14, 0.1], COL.truss);
  o(w / 2 - 0.5, rail + 0.13, 0, [0.14, 0.14, d - 0.3], COL.crane);
  o(w / 2 - 0.5, rail - 0.03, 0.4, [0.24, 0.16, 0.22], COL.steel);
  o(w / 2 - 0.5, rail - 0.5, 0.4, [0.012, 0.8, 0.012], "#24262A");
  b(0, roof - 0.75, -d / 2 + 0.3, [w - 0.6, 0.05, 0.3], "#3A3E44"); // cable tray
  // high-bay lamps (the fixture; the glowing disc and the pool of light are drawn apart)
  for (const [x, z] of LAMPS) {
    o(x, roof - 0.1, z, [0.03, 0.24, 0.03], "#2A2C30");
    o(x, roof - 0.26, z, [0.38, 0.1, 0.38], "#2E3034");
    glow.push({ p: at(x, roof - 0.32, z), s: [0.3, 0.02, 0.3], c: "#FFD9A0" });
  }
  // office cabin by the gate, with a lit window strip
  const off = plant?.office;
  if (off) {
    b(off.x, off.h / 2 + 0.12, off.z, [off.w, off.h, off.d], COL.cabin);
    b(off.x, off.h + 0.16, off.z, [off.w + 0.12, 0.08, off.d + 0.12], COL.cabinTrim);
    b(off.x + off.w / 2 - 0.25, 0.62, off.z + off.d / 2 + 0.005, [0.34, 1.0, 0.02], COL.cabinTrim); // door
    b(off.x - 0.2, off.h + 0.3, off.z - 0.15, [0.5, 0.22, 0.32], "#4B4F55"); // AC unit
    glow.push({ p: at(off.x - 0.2, 1.25, off.z + off.d / 2 + 0.01), s: [0.8, 0.32, 0.02], c: "#B8925C" });
  }
  // floor: the central walkway, the walk in from the gate, yellow edge lines, bay boxes round each machine
  mk(0, 0.02, w - 1.0, 1.15, COL.walk);
  mk(0, d / 4 + 0.3, g1 - g0 - 0.2, d / 2 - 0.6, COL.walk);
  for (const z of [-0.56, 0.6]) mk(0, z, w - 1.0, 0.045, COL.line);
  for (const x of [g0 + 0.1, g1 - 0.1]) mk(x, d / 4 + 0.34, 0.045, d / 2 - 0.68, COL.line);
  const lay = plant?.factories[fid];
  for (const m of Object.values(lay?.machines ?? {})) {
    const bw = 2.5,
      bd = 1.35;
    for (const dz of [-bd / 2, bd / 2]) mk(m.x, m.z + dz, bw, 0.035, COL.bay);
    for (const dx of [-bw / 2, bw / 2]) mk(m.x + dx, m.z, 0.035, bd, COL.bay);
  }
  for (let k = 0; k < 6; k++) mk(-w / 2 + 0.45, -1.6 + k * 0.32, 0.5, 0.06, COL.line, 0.6); // hatching by the panels
  return { base, over, marks, glow };
}

/** Corrugated sheet with skylight strips: a small canvas texture, colour and alpha. */
function roofTextures() {
  const W = 512;
  const cv = document.createElement("canvas");
  cv.width = W;
  cv.height = 4;
  const g = cv.getContext("2d") as CanvasRenderingContext2D;
  const a = document.createElement("canvas");
  a.width = W;
  a.height = 4;
  const ga = a.getContext("2d") as CanvasRenderingContext2D;
  for (let x = 0; x < W; x++) {
    const sky = (x / W) * 4 - Math.floor((x / W) * 4) > 0.8; // a skylight strip in every quarter
    const corr = 0.5 + 0.5 * Math.sin((x / W) * Math.PI * 2 * 46);
    const v = sky ? 150 + corr * 20 : 52 + corr * 16;
    g.fillStyle = sky ? `rgb(${v - 10},${v},${v + 12})` : `rgb(${v},${v + 2},${v + 6})`;
    g.fillRect(x, 0, 1, 4);
    const al = sky ? 90 : 255;
    ga.fillStyle = `rgb(${al},${al},${al})`;
    ga.fillRect(x, 0, 1, 4);
  }
  const map = new THREE.CanvasTexture(cv);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = THREE.RepeatWrapping;
  const alpha = new THREE.CanvasTexture(a);
  alpha.wrapS = THREE.RepeatWrapping;
  return { map, alpha };
}

/** The name board over the gate: English and the local script, drawn once the web fonts are ready. */
function useBoard(f: Factory) {
  const tex = useMemo(() => {
    const cv = document.createElement("canvas");
    cv.width = 1024;
    cv.height = 200;
    const t = new THREE.CanvasTexture(cv);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 4;
    return t;
  }, []);
  useEffect(() => {
    let on = true;
    const draw = () => {
      if (!on) return;
      const cv = tex.image as HTMLCanvasElement;
      const g = cv.getContext("2d") as CanvasRenderingContext2D;
      g.fillStyle = "#15171A";
      g.fillRect(0, 0, cv.width, cv.height);
      g.fillStyle = C.accent;
      g.fillRect(0, 0, 14, cv.height);
      g.fillStyle = "#EDEAE4";
      g.font = "700 64px Inter, 'Space Grotesk', sans-serif";
      g.textBaseline = "middle";
      g.fillText(f.name, 44, 66);
      g.fillStyle = "#A9A59D";
      g.font = "500 54px 'Noto Sans Devanagari', 'Noto Sans Gujarati', sans-serif";
      g.fillText(f.name_local ?? f.area_local, 44, 146);
      tex.needsUpdate = true;
    };
    draw();
    Promise.all([
      document.fonts.load("700 64px Inter"),
      document.fonts.load("500 54px 'Noto Sans Devanagari'", f.name_local ?? f.area_local),
    ])
      .then(draw)
      .catch(() => undefined);
    return () => {
      on = false;
    };
  }, [tex, f.name, f.name_local, f.area_local]);
  useEffect(() => () => tex.dispose(), [tex]);
  return tex;
}

function Board({ f, at }: { f: Factory; at: THREE.Vector3 }) {
  const tex = useBoard(f);
  return (
    <mesh position={[at.x, SHED.roof + 0.45, at.z + SHED.d / 2 + 0.16]}>
      <planeGeometry args={[3.4, 0.66]} />
      <meshStandardMaterial
        map={tex}
        roughness={0.7}
        emissive="#ffffff"
        emissiveMap={tex}
        emissiveIntensity={0.18}
      />
    </mesh>
  );
}

const POOL_VS = /* glsl */ `
attribute float aOn; varying vec2 vUv; varying float vOn;
void main() { vUv = uv; vOn = aOn; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }`;
const POOL_FS = /* glsl */ `
varying vec2 vUv; varying float vOn;
void main() {
  float r = length(vUv * 2.0 - 1.0);
  float a = exp(-r * r * 3.2) * 0.16 * vOn;
  if (a < 0.003) discard;
  gl_FragColor = vec4(1.0, 0.78, 0.52, a);
}`;

export function Buildings({
  factories,
  plant,
  roofs,
  cuts,
}: {
  factories: Factory[];
  plant: Plant | undefined;
  roofs: boolean;
  cuts: boolean[];
}) {
  const n = factories.length;
  const parts = useMemo(() => {
    const all = { base: [] as Piece[], over: [] as Piece[], marks: [] as Piece[], glow: [] as Piece[] };
    factories.forEach((f, i) => {
      const p = shedPieces(shedCenter(i, n), plant, f.id);
      all.base.push(...p.base);
      all.over.push(...p.over);
      all.marks.push(...p.marks);
      all.glow.push(...p.glow);
    });
    return all;
  }, [factories, n, plant]);

  const mats = useMemo(
    () => ({
      steel: new THREE.MeshStandardMaterial({ roughness: 0.62, metalness: 0.35 }),
      mark: new THREE.MeshStandardMaterial({ roughness: 0.9, metalness: 0 }),
      glow: new THREE.MeshBasicMaterial({ toneMapped: false }),
    }),
    [],
  );
  const roof = useMemo(() => {
    const { map, alpha } = roofTextures();
    map.repeat.set(SHED.w / 2.1, 1);
    alpha.repeat.set(SHED.w / 2.1, 1);
    return new THREE.MeshStandardMaterial({
      map,
      alphaMap: alpha,
      transparent: true,
      opacity: 0.9,
      depthWrite: false,
      roughness: 0.55,
      metalness: 0.45,
      side: THREE.DoubleSide,
    });
  }, []);
  const poolGeo = useMemo(() => {
    const g = new THREE.PlaneGeometry(3.4, 3.4).rotateX(-Math.PI / 2);
    g.setAttribute("aOn", new THREE.InstancedBufferAttribute(new Float32Array(n * LAMPS.length).fill(1), 1));
    return g;
  }, [n]);
  const poolMat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: POOL_VS,
        fragmentShader: POOL_FS,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    [],
  );
  useEffect(
    () => () => {
      Object.values(mats).forEach((m) => m.dispose());
      roof.dispose();
      poolGeo.dispose();
      poolMat.dispose();
    },
    [mats, roof, poolGeo, poolMat],
  );

  const pools = useRef<THREE.InstancedMesh>(null);
  const lamps = useRef<THREE.InstancedMesh>(null);
  const lights = useRef<(THREE.PointLight | null)[]>([]);
  const dim = useRef<number[]>([]);
  const fwd = useMemo(() => new THREE.Vector3(), []);
  const col = useMemo(() => new THREE.Color(), []);
  const lampCol = useMemo(() => new THREE.Color("#FFD9A0").multiplyScalar(2.2), []);

  useFrame(({ camera }, dt) => {
    // the roof fades to a ghost when the camera looks down into the sheds, and is solid from low angles
    camera.getWorldDirection(fwd);
    const down = THREE.MathUtils.smoothstep(-fwd.y, 0.3, 0.62);
    roof.opacity = 0.92 - 0.8 * down;
    const k = 1 - Math.exp(-dt * 3);
    const on = pools.current?.geometry.getAttribute("aOn") as THREE.InstancedBufferAttribute | undefined;
    factories.forEach((_, fi) => {
      dim.current[fi] = (dim.current[fi] ?? 1) + ((cuts[fi] ? 0 : 1) - (dim.current[fi] ?? 1)) * k;
      const v = dim.current[fi];
      for (let j = 0; j < LAMPS.length; j++) {
        on?.setX(fi * LAMPS.length + j, v);
        lamps.current?.setColorAt(fi * LAMPS.length + j, col.copy(lampCol).multiplyScalar(0.08 + 0.92 * v));
      }
      const l = lights.current[fi];
      if (l) l.intensity = 7 * v;
    });
    if (on) on.needsUpdate = true;
    if (lamps.current?.instanceColor) lamps.current.instanceColor.needsUpdate = true;
  });

  const lampPieces = useMemo(() => parts.glow.filter((g) => g.c === "#FFD9A0"), [parts.glow]);
  const windowPieces = useMemo(() => parts.glow.filter((g) => g.c !== "#FFD9A0"), [parts.glow]);
  const poolPieces = useMemo(
    () =>
      factories.flatMap((_, i) => {
        const c = shedCenter(i, n);
        return LAMPS.map(([x, z]) => ({
          p: [c.x + x, 0.13, c.z + z] as [number, number, number],
          s: [1, 1, 1] as [number, number, number],
          c: "#fff",
        }));
      }),
    [factories, n],
  );

  return (
    <group>
      <Static items={parts.base} material={mats.steel} occlude />
      <group visible={roofs}>
        <Static items={parts.over} material={mats.steel} />
        {factories.map((_, i) => {
          const c = shedCenter(i, n);
          const L = Math.hypot(SHED.d / 2, SHED.rise);
          const tilt = Math.atan2(SHED.rise, SHED.d / 2);
          return [-1, 1].map((sgn) => (
            <mesh
              key={`${i}${sgn}`}
              material={roof}
              renderOrder={6}
              position={[c.x, SHED.roof + SHED.rise / 2 + 0.13, c.z + (sgn * SHED.d) / 4]}
              rotation={[-Math.PI / 2 + sgn * tilt, 0, 0]}
            >
              <planeGeometry args={[SHED.w + 0.3, L + 0.12]} />
            </mesh>
          ));
        })}
      </group>
      <Static items={parts.marks} material={mats.mark} shadows={false} />
      <Static items={windowPieces} material={mats.glow} shadows={false} />
      <instancedMesh
        ref={lamps}
        args={[UNIT_CYL, mats.glow, Math.max(1, lampPieces.length)]}
        visible={roofs}
        frustumCulled={false}
        onUpdate={(m) => {
          lampPieces.forEach((p, i) => {
            m.setMatrixAt(
              i,
              new THREE.Matrix4().compose(
                new THREE.Vector3(...p.p),
                new THREE.Quaternion(),
                new THREE.Vector3(0.3, 0.02, 0.3),
              ),
            );
            m.setColorAt(i, lampCol);
          });
          m.count = lampPieces.length;
          m.instanceMatrix.needsUpdate = true;
        }}
      />
      <instancedMesh
        ref={pools}
        args={[poolGeo, poolMat, Math.max(1, poolPieces.length)]}
        renderOrder={1}
        frustumCulled={false}
        onUpdate={(m) => {
          poolPieces.forEach((p, i) => m.setMatrixAt(i, new THREE.Matrix4().makeTranslation(...p.p)));
          m.count = poolPieces.length;
          m.instanceMatrix.needsUpdate = true;
        }}
      />
      <group visible={roofs}>
        {factories.map((f, i) => (
          <Board key={f.id} f={f} at={shedCenter(i, n)} />
        ))}
      </group>
      {factories.map((f, i) => {
        const c = shedCenter(i, n);
        return (
          <pointLight
            key={f.id}
            ref={(l) => {
              lights.current[i] = l;
            }}
            position={[c.x, SHED.roof - 0.5, c.z]}
            color="#FFC98A"
            intensity={7}
            distance={9}
            decay={1.6}
          />
        );
      })}
    </group>
  );
}
