// One machine, close up. The same pieces the floor draws (scene/layout.ts SHAPES), one mesh each so a
// part can be coloured by its health, hovered and pulled apart. Its parts move as on the floor (scene/rig.ts) at
// the type's ASSUMED nameplate speed; the whole machine shakes with the live 1 s anomaly score; a part the
// diagnosis names glows red, a wear part on a machine at watch glows amber (steady). Nothing here is a measurement of a part:
// the colours come from server/machine_twin.py, which maps the one named fault onto the part it lives in.
import { Environment, Html, Lightformer, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree, type ThreeElements } from "@react-three/fiber";
import { cloneElement, useEffect, useMemo, useRef, type ReactElement } from "react";
import * as THREE from "three";
import { store, type Machine, type Shape } from "../api";
import { P } from "../iso/palette";
import { Pace } from "../scene/Keep";
import { ACCENT, beltLoop, MARK, PAINT, SHAPES, spinPart, type Paint, type Part } from "../scene/layout";
import { GEO, surfaceOf } from "../scene/geo";
import { MAX_DT, pose, VIS_SPEED, WRAP, type Motion } from "../scene/rig";
import { isRunning } from "../theme";
import { ANATOMY } from "./anatomy";

export type Health = "fault" | "suspect" | "ok";
export interface TwinPart {
  id: string;
  name: { en: string; hi: string };
  faults: string[];
  wears: boolean;
  health: Health;
}

const H = Math.PI / 2;
const GLOW: Record<Health, string> = { fault: P.alert, suspect: P.amber, ok: "#000000" };

function paint(part: Part, shape: Shape): string {
  return part.c === "accent" ? ACCENT[shape] : PAINT[part.c];
}

const _p = new THREE.Vector3();
const _q = new THREE.Quaternion();
const _e = new THREE.Euler();

/** The belt's rubber with its printed marks moving round the loop (same marks as on the floor). */
function beltMat(el: ReactElement<ThreeElements["meshStandardMaterial"]>, travel: { value: number }) {
  return cloneElement(el, {
    customProgramCacheKey: () => "dk-belt-close",
    onBeforeCompile: (sh) => {
      sh.uniforms.uTravel = travel;
      sh.vertexShader = sh.vertexShader
        .replace(
          "#include <common>",
          "#include <common>\nattribute vec2 aLoop; uniform float uTravel; varying float vMark;",
        )
        .replace("#include <begin_vertex>", "#include <begin_vertex>\nvMark = aLoop.x + uTravel;");
      sh.fragmentShader = sh.fragmentShader
        .replace("#include <common>", "#include <common>\nvarying float vMark;")
        .replace(
          "#include <color_fragment>",
          `#include <color_fragment>
           float bw = fwidth(vMark);
           float mark = 1.0 - smoothstep(0.08 - bw, 0.08 + bw, abs(fract(vMark) - 0.5));
           diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.55, 0.52, 0.47), mark * 0.8);`,
        );
    },
  });
}

interface Props {
  m: Machine;
  parts: TwinPart[];
  rpm: number | null;
  explode: number; // 0 = assembled, 1 = pulled apart
  hovered: string | null;
  onHover: (id: string | null) => void;
  reduced: boolean;
  /** resting camera distance (the floor screen's small "Look inside" panel sits closer) */
  dist?: number;
}

export function MachineModel(props: Props) {
  return (
    <Canvas
      frameloop="never" // Pace draws
      resize={{ debounce: { scroll: 50, resize: 150 } }} // resize once, not every frame (a resize clears the canvas)
      dpr={[1, 2]}
      shadows="percentage"
      gl={{ antialias: true, toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.05 }}
      camera={{
        position: new THREE.Vector3(3.6, 2.2, 4.0).setLength(props.dist ?? 5.8).toArray(),
        fov: 34,
        near: 0.1,
        far: 60,
      }}
      onPointerMissed={() => props.onHover(null)}
    >
      <Pace />
      <color attach="background" args={[P.bg0]} />
      <fog attach="fog" args={[P.bg0, 9, 18]} />
      <hemisphereLight args={["#FFE4C8", "#2A2520", 0.55]} />
      <directionalLight
        position={[4, 7, 3]}
        intensity={2.6}
        color="#FFF1DE"
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.0003}
        shadow-normalBias={0.02}
      />
      <directionalLight position={[-5, 3, -4]} intensity={0.9} color="#FFC48A" />
      <Studio />
      <Entrance reduced={props.reduced} dist={props.dist ?? 5.8} />
      <OrbitControls
        target={[0, 0.5, 0]}
        enablePan={false}
        minDistance={Math.min(2.6, (props.dist ?? 5.8) * 0.8)}
        maxDistance={9}
        maxPolarAngle={Math.PI * 0.49}
        autoRotate={!props.reduced}
        autoRotateSpeed={0.5}
      />
      <Floor />
      <Body {...props} />
    </Canvas>
  );
}

/** A soft studio for reflections: warm overhead softboxes and a dim orange rim, baked once. */
export function Studio() {
  return (
    <Environment resolution={256} frames={1}>
      <color attach="background" args={["#0d0c0b"]} />
      <Lightformer
        form="rect"
        intensity={2.2}
        color="#fff1dc"
        position={[0, 5, 0]}
        rotation-x={Math.PI / 2}
        scale={[8, 3, 1]}
      />
      <Lightformer
        form="rect"
        intensity={1.1}
        color="#ffe2bf"
        position={[-5, 2, 2]}
        rotation-y={Math.PI / 2}
        scale={[6, 2, 1]}
      />
      <Lightformer
        form="rect"
        intensity={0.8}
        color="#ffd2a1"
        position={[5, 1.5, -2]}
        rotation-y={-Math.PI / 2}
        scale={[5, 1.5, 1]}
      />
      <Lightformer form="ring" intensity={0.6} color="#ff7a2a" position={[0, 1, -6]} scale={3} />
    </Environment>
  );
}

/** Dolly in from far on the first second, then hand over to the orbit controls. */
function Entrance({ reduced, dist }: { reduced: boolean; dist: number }) {
  const { camera } = useThree();
  const t0 = useRef<number | null>(null);
  useFrame(({ clock }) => {
    if (reduced) return;
    const t = clock.elapsedTime;
    if (t0.current === null) t0.current = t;
    const k = Math.min(1, (t - t0.current) / 1.4);
    const e = 1 - Math.pow(1 - k, 3);
    const far = 2.4 - 1.4 * e; // 2.4x the resting distance, easing to 1x
    if (k < 1) camera.position.setLength(dist * far);
  });
  return null;
}

function Floor() {
  return (
    <group>
      <mesh rotation={[-H, 0, 0]} position={[0, -0.001, 0]} receiveShadow>
        <circleGeometry args={[3.2, 64]} />
        <meshStandardMaterial color={P.floor} roughness={0.95} />
      </mesh>
      <gridHelper args={[6.4, 16, P.grid, P.grid]} position={[0, 0.002, 0]} />
      <mesh rotation={[-H, 0, 0]} position={[0, 0.003, 0]}>
        <ringGeometry args={[3.1, 3.2, 64]} />
        <meshBasicMaterial color={P.floorEdge} transparent opacity={0.5} />
      </mesh>
    </group>
  );
}

function Body({ m, parts, rpm, explode, hovered, onHover, reduced }: Props) {
  const shape = m.shape;
  const def = SHAPES[shape];
  const ana = ANATOMY[shape];
  const health = useMemo(
    () => Object.fromEntries(parts.map((p) => [p.id, p.health])) as Record<string, Health>,
    [parts],
  );
  const group = useRef<THREE.Group>(null);
  const moving = useRef(new Map<string, THREE.Mesh>());
  const run = useRef({ angle: 0, stroke: 0, speed: isRunning(m) ? 1 : 0, score: 0, travel: 0 });
  const belt = def.belts[0];

  useFrame(({ clock }, raw) => {
    const dt = Math.min(raw, MAX_DT);
    const t = clock.elapsedTime;
    const r = run.current;
    r.speed += ((isRunning(m) ? 1 : 0) - r.speed) * (1 - Math.exp(-dt * 1.4));
    r.score += ((store.frame[m.id]?.risk ?? 0) - r.score) * (1 - Math.exp(-dt * 1.5)); // slow: no jitter
    const w = ((rpm ?? 1440) / 60) * 2 * Math.PI * VIS_SPEED * r.speed * (reduced ? 0 : 1);
    r.angle = (r.angle + w * dt) % WRAP;
    r.stroke = (r.stroke + w * 1.6 * dt) % WRAP;
    if (belt) r.travel = (r.travel + (w * dt * def.spin[belt[0]].radius * 0.84) / MARK) % 1;
    beltTime.value = r.travel;
    // every moving piece, from where it rests (pulled apart or not) to where it is now
    for (const { key, part } of movers) {
      const mesh = moving.current.get(key);
      if (!mesh) continue;
      const mo = part.mo as Motion;
      if (mo.k === "flow") {
        const s = Math.max(0.0001, r.speed);
        mesh.scale.set(part.s[0] * s, part.s[1], part.s[2] * s);
        continue;
      }
      _p.fromArray(part.p);
      _q.setFromEuler(_e.set(...(part.r ?? [0, 0, 0])));
      pose(mo, r, _p, _q);
      const [x, y, z] = pull(part.p);
      mesh.position.set(_p.x + x - part.p[0], _p.y + y - part.p[1], _p.z + z - part.p[2]);
      mesh.quaternion.copy(_q);
    }
    // still while healthy; shakes with the live score once it passes about three quarters of the alarm level
    const a = reduced ? 0 : 0.05 * Math.min(1.2, Math.max(0, r.score - 0.75)) * r.speed;
    group.current?.position.set(
      a * Math.sin(t * 47) * Math.sin(t * 3.1),
      a * 0.4 * Math.sin(t * 59),
      a * Math.sin(t * 53),
    );
  });

  const centre = useMemo(() => new THREE.Vector3(0, 0.5, 0), []);
  const pull = (p: [number, number, number]) => {
    // pulled apart: every piece slides away from the machine's centre, more the further out it sits
    const d = new THREE.Vector3(p[0], p[1], p[2]).sub(centre);
    return [
      p[0] + d.x * explode * 0.7,
      p[1] + Math.max(0, d.y) * explode * 0.9,
      p[2] + d.z * explode * 0.7,
    ] as [number, number, number];
  };
  const matFor = (id: string | null, base: string, surf: Paint = "body", moves = false) => {
    const [rough, metal] = surfaceOf(surf, moves);
    const h = id ? (health[id] ?? "ok") : "ok";
    const hot = id !== null && hovered === id;
    const glow = h === "fault" ? 0.6 : h === "suspect" ? 0.22 : 0; // steady, and the part's own shape still reads
    return (
      <meshStandardMaterial
        color={hot ? "#FFFFFF" : base}
        emissive={h === "ok" ? (hot ? P.cyan : "#000000") : GLOW[h]}
        emissiveIntensity={hot && h === "ok" ? 0.35 : glow}
        roughness={rough}
        metalness={metal}
        envMapIntensity={0.9}
      />
    );
  };
  const hover = (id: string | null) => ({
    onPointerOver: (e: { stopPropagation: () => void }) => {
      e.stopPropagation();
      onHover(id);
    },
    onPointerOut: () => onHover(null),
  });

  const pieces = useMemo<{ id: string | null; part: Part; key: string }[]>(
    () => [
      ...def.parts.map((part, k) => ({ id: ana.parts[k] ?? null, part, key: `p${k}` })),
      ...ana.extra.map((x, k) => ({ id: x.id, part: x.part, key: `x${k}` })),
      ...def.spin.map((s, k) => ({ id: ana.spin[k] ?? null, part: spinPart(s), key: `s${k}` })),
    ],
    [def, ana],
  );
  const movers = useMemo(() => pieces.filter((p) => p.part.mo), [pieces]);
  const beltGeo = useMemo(() => def.belts.map(([a, b]) => beltLoop(def.spin[a], def.spin[b])), [def]);
  useEffect(() => () => beltGeo.forEach((g) => g.dispose()), [beltGeo]);
  const beltTime = useMemo(() => ({ value: 0 }), []);
  const labelled = parts.find((p) => p.id === hovered);
  const labelAt = useMemo(() => {
    if (!hovered) return null;
    const piece = pieces.find((p) => p.id === hovered);
    return piece ? pull(piece.part.p) : null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hovered, explode, shape]);

  return (
    <group ref={group}>
      {pieces.map(({ id, part, key }) => (
        <mesh
          key={key}
          ref={(o) => {
            if (part.mo && o) moving.current.set(key, o);
          }}
          // a moving piece is placed by the frame loop alone, so a re-render cannot jerk it back to rest
          {...(part.mo ? {} : { position: pull(part.p), rotation: part.r ?? [0, 0, 0] })}
          scale={part.s}
          castShadow
          receiveShadow
          {...hover(id)}
        >
          <primitive object={GEO[part.g]} attach="geometry" dispose={null} />
          {matFor(id, paint(part, shape), part.c, !!part.mo)}
        </mesh>
      ))}
      {explode < 0.05 &&
        beltGeo.map((g) => (
          <mesh key={g.uuid} geometry={g} castShadow dispose={null} {...hover(ana.belt)}>
            {beltMat(matFor(ana.belt, "#1E1B18", "rubber"), beltTime)}
          </mesh>
        ))}
      {labelled && labelAt && (
        <Html position={[labelAt[0], labelAt[1] + 0.35, labelAt[2]]} center style={{ pointerEvents: "none" }}>
          <div className={`mt-tip ${labelled.health}`}>
            <b>{labelled.name.en}</b>
            <span lang="hi">{labelled.name.hi}</span>
            <i>
              {labelled.health === "fault"
                ? "named by the diagnosis"
                : labelled.health === "suspect"
                  ? "wear part, machine at watch"
                  : "nothing points here"}
            </i>
          </div>
        </Html>
      )}
    </group>
  );
}
