// One machine, close up. The same pieces the floor draws (scene/layout.ts SHAPES), one mesh each so a
// part can be coloured by its health, hovered and pulled apart. Spinners turn at the type's ASSUMED
// nameplate speed; the whole machine shakes with the live 1 s anomaly score; a part the diagnosis names
// pulses red, a wear part on a machine at watch glows amber. Nothing here is a measurement of a part:
// the colours come from server/machine_twin.py, which maps the one named fault onto the part it lives in.
import { Environment, Html, Lightformer, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { store, type Machine, type Shape } from "../api";
import { P } from "../iso/palette";
import { ACCENT, beltRuns, PAINT, SHAPES, type Paint, type Part, type Spinner } from "../scene/layout";
import { GEO, SURFACE } from "../scene/geo";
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

const VIS_SPEED = 0.025; // on-screen turn rate = nameplate rpm x this (same as the floor)
const H = Math.PI / 2;
const ALIGN = {
  x: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -H),
  y: new THREE.Quaternion(),
  z: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), H),
};
const GLOW: Record<Health, string> = { fault: P.alert, suspect: P.amber, ok: "#000000" };

function paint(part: Part, shape: Shape): string {
  return part.c === "accent" ? ACCENT[shape] : PAINT[part.c];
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
      dpr={[1, 2]}
      shadows="soft"
      gl={{ antialias: true, toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.05 }}
      camera={{
        position: new THREE.Vector3(3.6, 2.2, 4.0).setLength(props.dist ?? 5.8).toArray(),
        fov: 34,
        near: 0.1,
        far: 60,
      }}
      onPointerMissed={() => props.onHover(null)}
    >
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
  const angle = useRef(0);
  const speed = useRef(isRunning(m) ? 1 : 0);
  const live = useRef(0);
  const [tick, setTick] = useState(0); // re-render the pulse every ~100 ms, cheaper than per-frame material churn

  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    const run = isRunning(m) ? 1 : 0;
    speed.current += (run - speed.current) * (1 - Math.exp(-dt * 1.4));
    const target = store.frame[m.id]?.risk ?? 0;
    live.current += (target - live.current) * (1 - Math.exp(-dt * 10));
    angle.current += dt * (rpm ?? 1440) * VIS_SPEED * speed.current * (reduced ? 0.25 : 1);
    const a = reduced ? 0 : (0.003 + 0.05 * Math.min(1.2, Math.max(0, live.current - 0.75))) * speed.current;
    if (group.current) {
      group.current.position.set(
        a * Math.sin(t * 47) * Math.sin(t * 3.1),
        a * 0.4 * Math.sin(t * 59),
        a * Math.sin(t * 53),
      );
    }
    if (Math.floor(t * 10) !== tick) setTick(Math.floor(t * 10));
  });

  const pulse = 0.55 + 0.45 * Math.sin((tick / 10) * 4.2); // 0.1..1, a slow heartbeat for the faulty part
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
  const matFor = (id: string | null, base: string, surf: Paint = "body") => {
    const h = id ? (health[id] ?? "ok") : "ok";
    const hot = id !== null && hovered === id;
    const glow = h === "fault" ? 0.25 + 0.75 * pulse : h === "suspect" ? 0.35 + 0.15 * pulse : 0;
    return (
      <meshStandardMaterial
        color={hot ? "#FFFFFF" : base}
        emissive={h === "ok" ? (hot ? P.cyan : "#000000") : GLOW[h]}
        emissiveIntensity={hot && h === "ok" ? 0.35 : glow}
        roughness={SURFACE[surf][0]}
        metalness={SURFACE[surf][1]}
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

  const pieces: { id: string | null; part: Part; key: string }[] = [
    ...def.parts.map((part, k) => ({ id: ana.parts[k] ?? null, part, key: `p${k}` })),
    ...ana.extra.map((x, k) => ({ id: x.id, part: x.part, key: `x${k}` })),
  ];
  const belts = def.belts.flatMap(([a, b], k) =>
    beltRuns(new THREE.Vector3(0, 0, 0), def.spin[a], def.spin[b], new THREE.Vector3(0, 0, 0)).map(
      (mat, j) => ({
        mat,
        key: `b${k}${j}`,
      }),
    ),
  );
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
          position={pull(part.p)}
          rotation={part.r ?? [0, 0, 0]}
          scale={part.s}
          castShadow
          receiveShadow
          {...hover(id)}
        >
          <primitive object={GEO[part.g]} attach="geometry" dispose={null} />
          {matFor(id, paint(part, shape), part.c)}
        </mesh>
      ))}
      {def.spin.map((s, k) => (
        <SpinnerMesh
          key={`s${k}`}
          s={s}
          at={pull(s.p)}
          angleRef={angle}
          mat={matFor(ana.spin[k] ?? null, s.blades ? "#4A4744" : PAINT.steel, s.blades ? "dark" : "steel")}
          {...hover(ana.spin[k] ?? null)}
        />
      ))}
      {explode < 0.05 &&
        belts.map(({ mat, key }) => (
          <mesh key={key} matrix={mat} matrixAutoUpdate={false} {...hover(ana.belt)}>
            <boxGeometry args={[1, 1, 1]} />
            {matFor(ana.belt, "#1E1B18", "rubber")}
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

/** A pulley (disc + one spoke) or a fan/impeller (hub + pitched blades), turning about its axis. */
function SpinnerMesh({
  s,
  at,
  angleRef,
  mat,
  ...hover
}: {
  s: Spinner;
  at: [number, number, number];
  angleRef: React.MutableRefObject<number>;
  mat: React.ReactNode;
  onPointerOver: (e: { stopPropagation: () => void }) => void;
  onPointerOut: () => void;
}) {
  const inner = useRef<THREE.Group>(null);
  useFrame(() => {
    if (inner.current) inner.current.rotation.y = angleRef.current * s.ratio;
  });
  const n = s.blades ?? 0;
  const d = n ? s.radius * 0.55 : s.radius * 2;
  const w = s.width * (n ? 2.2 : 1);
  useEffect(() => undefined, []);
  return (
    <group position={at} quaternion={ALIGN[s.axis]}>
      <group ref={inner}>
        <mesh scale={[d, w, d]} castShadow {...hover}>
          {n ? (
            <cylinderGeometry args={[0.5, 0.5, 1, 24]} />
          ) : (
            <primitive object={GEO.sheave} attach="geometry" dispose={null} />
          )}
          {mat}
        </mesh>
        {n === 0 && (
          <mesh scale={[s.radius * 1.9, s.width + 0.012, 0.035]} {...hover}>
            <boxGeometry args={[1, 1, 1]} />
            {mat}
          </mesh>
        )}
        {Array.from({ length: n }, (_, k) => (
          <group key={k} rotation={[0, (k * 2 * Math.PI) / n, 0]}>
            <mesh
              position={[s.radius * 0.5, 0, 0]}
              rotation={[0.45, 0, 0]}
              scale={[s.radius * 0.9, s.width * 0.9, s.radius * 0.28]}
              {...hover}
            >
              <boxGeometry args={[1, 1, 1]} />
              {mat}
            </mesh>
          </group>
        ))}
      </group>
    </group>
  );
}
