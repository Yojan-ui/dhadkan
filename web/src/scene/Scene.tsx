// The estate in 3D: the factory's digital twin. Warm hemisphere light + one key light with soft shadows,
// faint fog, ambient occlusion (N8AO), a pulsing outline on alerting machines, status rings, sensor nodes,
// conveyors and labels, all driven by /api/state (machine ids are the backend's). Around the machines: the
// simulated plant (utilities, cables, pipes and product lanes from /api/plant), lamps, workers and a forklift.
// Tools on the scene: Connections (what feeds what, and what one stop takes with it), Look inside (the
// selected machine opened up) and How it works (a guided walk through sensor -> model -> WhatsApp -> repair).
// Fills the centre column; labels are DOM, clipped to this column, and fade when hidden behind a shed.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Environment, Lightformer, OrbitControls } from "@react-three/drei";
import {
  Bloom,
  EffectComposer,
  N8AO,
  Outline,
  Selection,
  ToneMapping,
  Vignette,
} from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import * as THREE from "three";
import { usePlant, type Machine, type Meta, type State } from "../api";
import { C, inr, twinState, twinWords } from "../theme";
import { CameraRig, type Goal, type View } from "./CameraRig";
import { ArcLabels, Contagion, arcMaterial, useArcs } from "./Contagion";
import { Conveyors } from "./Conveyors";
import { useKeyed } from "./fx";
import { Decor, Lamps } from "./Decor";
import { Ground } from "./Ground";
import { Inside } from "./Inside";
import { Guard, Pace, plainOutput, plainShadows, Warm, useWarm } from "./Keep";
import { Label, LabelProjector } from "./labels";
import { Life } from "./Life";
import { PlantMesh } from "./Plant";
import { KIND_COLOUR, KIND_WORD, UTIL_AT, utilPoint } from "./plantLayout";
import { STEPS, Tour } from "./Tour";
import { daysShort } from "../ui/Attention";
import { SHED, TOP, estateExtent, machinePositions, shedCenter } from "./layout";
import { Machines } from "./Machines";
import { Rig, slots } from "./rig";
import { Rings } from "./Rings";
import { RouteLabels, RouteMesh, routeMaterials, useRoute } from "./Route";
import { Sensors } from "./Sensors";
import { StackLights } from "./StackLights";
import { Atmosphere } from "./Atmosphere";

interface Props {
  state: State;
  machines: Machine[]; // state.machines, with the time-machine reading swapped in for the selected one
  meta: Meta;
  view: View;
  reduced: boolean;
  hover: string | null;
  onHover: (id: string | null) => void;
  onView: (v: View) => void;
  /** open the Demo mode panel (the walkthrough's button) */
  onDemo?: () => void;
  /** told when the inside view opens and closes: a phone has no room for it and the machine's panel at once */
  onInside?: (open: boolean) => void;
  /** phones: no shadows, post-processing or dust, a lower pixel ratio, and fewer labels */
  lite?: boolean;
  /** fingers, not a mouse: bigger turns and shorter button words */
  touch?: boolean;
}

const BG = "#0e0d0c";
const DIR_WIDE = new THREE.Vector3(0, 1.25, 1).normalize(); // square on from the road side, ~51 deg down (sees into the sheds); the sway adds the angle
// portrait phones: steeper (~63 deg down), so the sheds' depth fills the tall screen instead of empty sky
const DIR_TALL = new THREE.Vector3(0, 2, 1).normalize();
const FOV = 28;
const FILL = 0.92; // the estate fills most of the view
// a picked machine is seen three-quarter on from the aisle, lower than the estate view, so its motor,
// pulleys and belt read side on and the overhead pipe rack stays out of the frame
const MDIR = new THREE.Vector3(0.5, 0.95, 1).normalize();

/** Camera distance and target that frame a box (x/z extent, 0..height) at FILL of the view. */
function frame(minX: number, maxX: number, minZ: number, maxZ: number, height: number, aspect: number): Goal {
  const dir = aspect < 0.9 ? DIR_TALL : DIR_WIDE;
  const right = new THREE.Vector3(0, 1, 0).cross(dir).normalize();
  const up = dir.clone().cross(right).normalize();
  let r0 = Infinity,
    r1 = -Infinity,
    u0 = Infinity,
    u1 = -Infinity;
  for (const x of [minX, maxX])
    for (const z of [minZ, maxZ])
      for (const y of [0, height]) {
        const p = new THREE.Vector3(x, y, z);
        r0 = Math.min(r0, p.dot(right));
        r1 = Math.max(r1, p.dot(right));
        u0 = Math.min(u0, p.dot(up));
        u1 = Math.max(u1, p.dot(up));
      }
  const fwd = new THREE.Vector3(-dir.x, 0, -dir.z).normalize();
  const target = right
    .clone()
    .multiplyScalar((r0 + r1) / 2)
    .addScaledVector(fwd, (u0 + u1) / 2 / fwd.dot(up))
    .setY(0.6)
    .add(new THREE.Vector3(0, 0, 0.35)); // the sheds sit in the middle of the view, the road below them
  const tv = Math.tan(THREE.MathUtils.degToRad(FOV / 2));
  // portrait screens (phones, upright tablets): only the outer utility yards may run off the sides; every shed stays in view
  const crop = aspect < 0.9 ? 0.9 : 1;
  const dist = Math.max((u1 - u0) / 2 / tv, ((r1 - r0) / 2 / (tv * aspect)) * crop) / FILL;
  return { target, pos: target.clone().addScaledVector(dir, dist) };
}

function goalFor(view: View, meta: Meta, pos: Record<string, THREE.Vector3>, aspect: number): Goal {
  const n = meta.factories.length;
  if (view.kind === "machine" && pos[view.id]) {
    const p = pos[view.id];
    const target = p.clone().add(new THREE.Vector3(view.close ? 0.1 : 0.25, view.close ? 0.5 : 0.55, 0));
    return { target, pos: target.clone().addScaledVector(MDIR, view.close ? 4.4 : 6.6) }; // double click: closer
  }
  if (view.kind === "shed") {
    const i = meta.factories.findIndex((f) => f.id === view.factory);
    if (i >= 0) {
      const c = shedCenter(i, n);
      return frame(
        c.x - SHED.w / 2 - 0.4,
        c.x + SHED.w / 2 + 0.4,
        -SHED.d / 2 - 0.3,
        SHED.d / 2 + 0.6,
        SHED.roof + 0.7,
        aspect,
      );
    }
  }
  const e = estateExtent(n);
  // the sheds and their utility yards fill the view; the road is just a strip along the bottom
  return frame(e.minX + 0.6, e.maxX, -SHED.d / 2 - 1.2, SHED.d / 2 + 1.4, SHED.roof + 0.4, aspect);
}

/** ?debug: draw calls and frame rate, written into a DOM node outside the canvas. */
function Stats({ out }: { out: React.RefObject<HTMLDivElement | null> }) {
  // the composer renders several passes per frame, so count a whole frame, not the last pass
  const gl = useThree((st) => st.gl);
  const acc = useRef({ frames: 0, last: performance.now() });
  useEffect(() => {
    gl.info.autoReset = false;
    return () => {
      gl.info.autoReset = true;
    };
  }, [gl]);
  useFrame(() => {
    const a = acc.current;
    a.frames++;
    const now = performance.now();
    if (now - a.last > 1000 && out.current) {
      out.current.textContent = `${Math.round((a.frames * 1000) / (now - a.last))} fps · ${gl.info.render.calls} draw calls · ${gl.info.render.triangles} tris per frame`;
      a.frames = 0;
      a.last = now;
    }
    gl.info.reset();
  }, -1);
  return null;
}

/** A soft orange light over each alerting machine (a fixed pool of 3, so shaders never recompile). */
function AlertLights({
  machines,
  pos,
}: {
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  reduced: boolean;
}) {
  const lights = useRef<(THREE.PointLight | null)[]>([]);
  const alerting = machines
    .filter((m) => (m.status === "alarm" || m.status === "early_match") && pos[m.id])
    .slice(0, 3);
  useFrame(() => {
    lights.current.forEach((l, i) => {
      if (!l) return;
      const m = alerting[i];
      if (!m) {
        l.intensity = 0;
        return;
      }
      const p = pos[m.id];
      l.position.set(p.x, p.y + TOP[m.shape] * 0.8, p.z + 0.9); // in front, so it lights the machine, not the pipe over it
      l.intensity = 4; // steady alert light: no blinking
    });
  });
  return (
    <>
      {[0, 1, 2].map((i) => (
        <pointLight
          key={i}
          ref={(l) => {
            lights.current[i] = l;
          }}
          color={C.accent}
          intensity={0}
          distance={4.5}
          decay={2}
        />
      ))}
    </>
  );
}

export default function Scene({
  state,
  machines,
  meta,
  view,
  reduced,
  hover,
  onHover,
  onView,
  onDemo,
  onInside,
  lite = false,
  touch = false,
}: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const [aspect, setAspect] = useState(1.4);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setAspect(el.clientWidth / Math.max(1, el.clientHeight)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const factories = meta.factories;
  const n = factories.length;
  const pos = useKeyed(machines.map((m) => m.id + m.factory).join(), () =>
    machinePositions(factories, machines),
  );
  // the numbers that drive every moving piece (scene/rig.ts); a new one only when the plant outgrows it
  const rigSize = Math.max(16, Math.ceil(slots(machines.length, n).count / 16) * 16);
  const rig = useMemo(() => new Rig(rigSize), [rigSize]);
  const goal = useMemo(() => goalFor(view, meta, pos, aspect), [view, meta, pos, aspect]);
  const selected = view.kind === "machine" ? view.id : null;
  // the fog starts just past what the camera frames: a phone held upright sits twice as far back, and a fixed
  // fog would grey the whole estate out
  const fogNear = Math.max(30, goal.pos.distanceTo(goal.target) - 2);
  const debug = new URLSearchParams(location.search).has("debug");
  const noPost = lite || new URLSearchParams(location.search).has("nopost"); // debug: measure the scene alone
  const statsEl = useRef<HTMLDivElement>(null);
  const arcs = useArcs();
  // bumped when the graphics card drops the view: a new canvas is built in its place (see Keep.tsx)
  const [life, setLife] = useState(0);
  const relive = useCallback(() => setTimeout(() => setLife((k) => k + 1), 250), []);
  const warm = useWarm(() => [...routeMaterials(), arcMaterial(true)]);
  const plan = useRoute(state.route, factories, machines, meta.technician.day_start, reduced);
  const inMachine = view.kind === "machine";
  const ext = estateExtent(n);
  const atRisk: Record<string, number> = {};
  for (const m of machines) atRisk[m.factory] = (atRisk[m.factory] ?? 0) + m.rupees_at_risk;
  const alerting = machines.filter((m) => (m.status === "alarm" || m.status === "early_match") && pos[m.id]);

  const pick = (id: string) => onView({ kind: "machine", id });
  const plantData = usePlant();
  const [connections, setConnections] = useState(false);
  const [tour, setTour] = useState<number | null>(null);
  const [inside, setInside] = useState(false);
  const before = useRef<{ view: View; connections: boolean } | null>(null);
  const step = tour !== null ? STEPS[tour] : null;
  const ctx = { meta, machines };
  const goStep = useCallback(
    (i: number) => {
      const st = STEPS[i];
      if (!st) return;
      setTour(i);
      setInside(false);
      onView(st.view({ meta, machines }));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [meta, machines.length, onView],
  );
  const startTour = () => {
    before.current = { view, connections };
    goStep(0);
  };
  const endTour = useCallback(() => {
    setTour(null);
    if (before.current) {
      onView(before.current.view);
      setConnections(before.current.connections);
    }
    before.current = null;
  }, [onView]);
  useEffect(() => {
    if (tour === null && !inside) return;
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault(); // one Esc closes one layer: ui/Shortcuts.tsx leaves this one alone
      if (tour !== null) endTour();
      else setInside(false);
    };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [tour, inside, endTour]);
  useEffect(() => {
    if (view.kind !== "machine") setInside(false);
    else if (view.close && tour === null) setInside(true); // double click opens the machine up
  }, [view, tour]);
  useEffect(() => onInside?.(inside), [inside, onInside]);
  const showLinks = step ? Boolean(step.connections) : connections;
  const focus = step?.focus ? step.focus(ctx) : selected;
  const cascade = plantData && focus && showLinks ? (plantData.cascade[focus] ?? null) : null;
  const names = Object.fromEntries(machines.map((m) => [m.id, m.name]));
  const fIdx = Object.fromEntries(factories.map((f, i) => [f.id, i]));
  const selM = selected ? machines.find((m) => m.id === selected) : undefined;
  // Fixed sharpness and effects for the whole visit. Changing either on the fly (the old frame-rate monitor
  // did) resizes the canvas and rebuilds the effects, which shows as the 3D view going black for a moment.
  const dpr = lite ? 1 : Math.min(1.5, window.devicePixelRatio || 1);
  const lowFx = lite;

  return (
    <div className="scene" ref={wrap}>
      <Canvas
        key={life}
        resize={{ debounce: { scroll: 50, resize: 150 } }} // resize once, not every frame (a resize clears the canvas)
        shadows={lite ? false : "percentage"}
        flat
        frameloop="never" // Pace draws
        dpr={dpr}
        gl={{ antialias: false, powerPreference: "high-performance" }}
        camera={{ fov: FOV, near: 0.5, far: 200, position: goal.pos.toArray() }}
        onPointerMissed={() => onHover(null)}
        style={{ background: BG }}
      >
        <Guard onLost={relive} />
        <Pace />
        <color attach="background" args={[BG]} />
        <fog attach="fog" args={[BG, fogNear, fogNear + 50]} />
        <Environment resolution={256} frames={1} environmentIntensity={0.55}>
          <Lightformer
            form="rect"
            intensity={2.4}
            color="#fff0da"
            position={[0, 12, 0]}
            rotation-x={Math.PI / 2}
            scale={[30, 8, 1]}
          />
          <Lightformer
            form="rect"
            intensity={1.2}
            color="#ffd9b0"
            position={[-14, 5, 6]}
            rotation-y={Math.PI / 2}
            scale={[16, 4, 1]}
          />
          <Lightformer
            form="rect"
            intensity={0.7}
            color="#ffc890"
            position={[14, 4, -6]}
            rotation-y={-Math.PI / 2}
            scale={[16, 3, 1]}
          />
          <Lightformer form="ring" intensity={0.5} color="#ff7a2a" position={[0, 3, -16]} scale={6} />
        </Environment>
        <hemisphereLight args={["#ffe4c8", "#2a2520", 0.75]} />
        <directionalLight
          position={[-9, 18, 12]}
          intensity={4.2}
          color="#fff1dc"
          castShadow
          shadow-mapSize={[2048, 2048]}
          shadow-bias={-0.0006}
          shadow-normalBias={0.045} // as wide as the soft edge, or surfaces speckle themselves with shadow
          shadow-radius={2}
          shadow-camera-left={-(ext.maxX - ext.minX) / 2 - 3}
          shadow-camera-right={(ext.maxX - ext.minX) / 2 + 3}
          shadow-camera-top={10}
          shadow-camera-bottom={-10}
          shadow-camera-near={1}
          shadow-camera-far={60}
        >
          <object3D attach="target" position={[(ext.maxX + ext.minX) / 2, 0, 0]} />
        </directionalLight>

        <Ground n={n} />
        <Decor n={n} />
        <Lamps n={n} show={view.kind === "cluster"} reduced={reduced} />
        <Selection>
          <Machines
            machines={machines}
            factories={factories}
            pos={pos}
            rpm={meta.nominal_rpm ?? {}}
            rig={rig}
            lite={lite}
            hover={hover}
            selected={selected}
            reduced={reduced}
            roofs={view.kind === "cluster"}
            onHover={onHover}
            onPick={pick}
            onInspect={(id) => onView({ kind: "machine", id, close: true })}
          />
          {!noPost && (
            <EffectComposer ref={plainOutput} multisampling={4} autoClear={false}>
              <N8AO
                ref={plainShadows}
                halfRes
                aoRadius={1}
                intensity={lowFx ? 0 : 1.6}
                distanceFalloff={0.7}
                color="black"
              />
              <Outline
                blur
                edgeStrength={6}
                pulseSpeed={0} // steady outline: no blinking
                visibleEdgeColor={0xff6a13}
                hiddenEdgeColor={0x7a2e08}
                xRay={false}
              />
              <Bloom
                mipmapBlur
                luminanceThreshold={1}
                luminanceSmoothing={0.2}
                intensity={lowFx ? 0.5 : 0.9}
                radius={0.7}
              />
              <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
              <Vignette offset={0.38} darkness={0.42} />
            </EffectComposer>
          )}
        </Selection>
        <Rings machines={machines} pos={pos} reduced={reduced} lite={lite} />
        <Conveyors factories={factories} machines={machines} reduced={reduced} rig={rig} lite={lite} />
        <Sensors
          machines={machines}
          factories={factories}
          pos={pos}
          linkUp={state.link.up}
          reduced={reduced}
        />
        {/* three extra lights make every surface's shader heavier: phones show alerts with the rings alone */}
        {!lite && <AlertLights machines={machines} pos={pos} reduced={reduced} />}
        <StackLights machines={machines} factories={factories} pos={pos} rig={rig} lite={lite} />
        <Atmosphere n={n} show={!lowFx} />
        {plantData && (
          <PlantMesh
            plant={plantData}
            factories={factories}
            machines={machines}
            pos={pos}
            reduced={reduced}
            show={showLinks}
            rig={rig}
            lite={lite}
            focus={focus}
            cascade={cascade}
          />
        )}
        <Life factories={factories} machines={machines} pos={pos} reduced={reduced} lite={lite} />
        <Warm materials={warm} lite={lite} />
        <group visible={!inMachine}>
          <Contagion arcs={arcs} machines={machines} pos={pos} reduced={reduced} />
          {plan && <RouteMesh plan={plan} reduced={reduced} />}
        </group>

        <OrbitControls
          makeDefault
          enableDamping
          dampingFactor={0.12}
          maxPolarAngle={1.3}
          minDistance={3}
          maxDistance={90}
          rotateSpeed={touch ? 0.6 : 1}
        />
        <CameraRig goal={goal} view={view} reduced={reduced} resumed={life > 0} />
        <LabelProjector />
        {debug && <Stats out={statsEl} />}
      </Canvas>
      <div className="labels">
        {!inMachine &&
          factories.map((f, i) => {
            const c = shedCenter(i, n);
            return (
              <Label
                key={f.id}
                // upright phones: at the back of the shed, clear of the tags on its machines
                at={[c.x, SHED.roof + 1.9, lite && aspect < 0.9 ? -SHED.d / 2 - 0.6 : 0]}
                className="pin-click"
                occlude
              >
                <button className="shed-label" onClick={() => onView({ kind: "shed", factory: f.id })}>
                  <span className="sl-name">
                    <span className="mono accent-soft">{f.id}</span>{" "}
                    {lite && aspect < 0.9 && view.kind === "cluster" ? f.name.split(" ")[0] : f.name}
                  </span>
                  {atRisk[f.id] > 0 && <small className="accent mono">{inr(atRisk[f.id])} at risk</small>}
                </button>
              </Label>
            );
          })}
        {alerting.map((m) => (
          <Label key={`alert-${m.id}`} at={pos[m.id].clone().setY(pos[m.id].y + TOP[m.shape] + 0.55)} occlude>
            {/* the name, and a countdown when there is one: the list and the panel say the rest */}
            <button className="alert-tag" onClick={() => pick(m.id)}>
              {m.name}
              {daysShort(m) && <span className="mono"> · {daysShort(m)}</span>}
            </button>
          </Label>
        ))}
        {machines.map((m) => {
          const p = pos[m.id];
          if (!p) return null;
          const st = twinState(m);
          const inShed = view.kind === "shed" && view.factory === m.factory;
          const focus = m.id === selected || m.id === hover;
          // phones: only the picked machine's tag in the whole-factory view, so the small screen stays readable
          const own = inShed || (!lite && view.kind === "cluster" && (st === "watch" || st === "offline"));
          if (!(focus || own) || alerting.some((a) => a.id === m.id)) return null; // alerting machines have their own tag
          const words = (
            <>
              <b>{m.name}</b>
              {(focus || inShed) && <> · {twinWords(m)}</>}
              {m.operating?.simulated && <span className="mtag-sim"> · demo</span>}
            </>
          );
          const look = `mtag mtag-${st} ${focus ? "mtag-focus" : ""}`;
          return (
            <Label
              key={`tag-${m.id}`}
              at={p.clone().setY(p.y + TOP[m.shape] + 0.3)}
              occlude={!focus && st === "normal"}
            >
              {/* a tag that is only there while the pointer is on its machine must not catch the pointer itself */}
              {own ? (
                <button className={look} onClick={() => pick(m.id)}>
                  {words}
                </button>
              ) : (
                <div className={look}>{words}</div>
              )}
            </Label>
          );
        })}
        {showLinks &&
          plantData &&
          factories.flatMap((f) =>
            (plantData.factories[f.id]?.utilities ?? [])
              .filter((u) => u in UTIL_AT && (view.kind !== "shed" || view.factory === f.id))
              .map((u) => {
                const at = utilPoint(u, fIdx[f.id], n);
                return (
                  <Label key={`u-${f.id}-${u}`} at={[at.x, at.y + 0.35, at.z]} occlude>
                    <div className="util-tag">
                      {plantData.utilities[u]?.label ?? u}
                      <small> · not monitored</small>
                    </div>
                  </Label>
                );
              }),
          )}
        {cascade &&
          cascade.stops.map((id) =>
            pos[id] ? (
              <Label key={`stop-${id}`} at={pos[id].clone().setY(pos[id].y + 0.25)}>
                <div className="stop-tag">would stop</div>
              </Label>
            ) : null,
          )}
        {!inMachine && <ArcLabels arcs={arcs} machines={machines} pos={pos} reduced={reduced} />}
        {!inMachine && plan && <RouteLabels plan={plan} reduced={reduced} short={lite && aspect < 0.9} />}
      </div>
      <div className="scene-tools">
        {view.kind !== "cluster" && (
          <button className="btn" onClick={() => onView({ kind: "cluster" })} title="Esc">
            {touch ? "\u2190 Factory" : "Whole factory view"}
          </button>
        )}
        <button
          className={`btn ${connections ? "on" : ""}`}
          aria-pressed={connections}
          onClick={() => setConnections((c) => !c)}
          title="what feeds what: power, air, water, product (demo layout)"
        >
          Connections
        </button>
        {selM && (
          <button
            className={`btn ${inside ? "on" : ""}`}
            aria-pressed={inside}
            onClick={() => setInside((v) => !v)}
            title="open the machine up (double-click a machine does the same)"
          >
            Look inside
          </button>
        )}
        <button className="btn" onClick={() => (tour === null ? startTour() : endTour())}>
          {tour === null ? "How it works" : "End walkthrough"}
        </button>
      </div>
      {showLinks && (
        <div className="links-key small" aria-label="connection colours">
          {(["power", "air", "water", "material"] as const).map((k) => (
            <span key={k}>
              <i style={{ background: KIND_COLOUR[k] }} />
              {KIND_WORD[k]}
            </span>
          ))}
          <span>
            <i className="accent-bg" />
            what one stop takes with it
          </span>
          <span className="muted">demo layout</span>
        </div>
      )}
      {cascade && !inside && (
        <div className="cascade-card" role="status">
          <b>If {names[cascade.machine] ?? cascade.machine} stops</b>
          <p>
            {cascade.covered_by.length
              ? `${cascade.covered_by.map((id) => names[id] ?? id).join(", ")} takes over: nothing else stops.`
              : cascade.stops.length
                ? `${cascade.stops.map((id) => names[id] ?? id).join(" → ")} stop${cascade.stops.length > 1 ? "" : "s"} too.`
                : "No other machine stops, but the line's output does."}
          </p>
          <p className="mono">
            <span className="accent">{inr(cascade.total_inr)}</span>
            <span className="muted">
              {" "}
              = {inr(cascade.own_inr)} breakdown + {inr(cascade.extra_inr)} idle wages downstream ·{" "}
              {cascade.downtime_h} h
            </span>
          </p>
          <p className="muted tiny">{cascade.label}</p>
        </div>
      )}
      {inside && selM && (
        <Inside
          m={selM}
          alerts={state.alerts}
          cascade={plantData?.cascade[selM.id] ?? null}
          names={names}
          reduced={reduced}
          onClose={() => setInside(false)}
        />
      )}
      {tour !== null && (
        <Tour
          step={tour}
          demoOn={state.replay.on || state.demo.on || !onDemo}
          onStep={goStep}
          onDemo={() => {
            endTour();
            onDemo?.();
          }}
          onEnd={endTour}
        />
      )}
      <div className="scene-foot">
        <div className="twin-legend small" aria-label="ring colours">
          <span className="tl tl-normal">normal</span>
          <span className="tl tl-watch">watch</span>
          <span className="tl tl-alert">alert</span>
          <span className="tl tl-offline">stopped / no signal</span>
          <span className="tl tl-learning">learning</span>
        </div>
        <div
          className="sim-chip small"
          title="The plant layout, utilities and people are a demo; machine sounds are real public recordings (DCASE, MIMII, NASA IMS)"
        >
          <i />
          DEMO plant · real recordings
        </div>
      </div>
      {debug && <div ref={statsEl} className="stats mono" data-testid="stats" />}
    </div>
  );
}
