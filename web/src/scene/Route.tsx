// The technician's route from the agent's plan_technician_route call, drawn on the estate road:
// base -> each shed's gate in visit order -> back to base in the other lane, with numbered stops
// and arrival times from route.timeline. After the owner approves, a marker drives it.
import { useEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { store, type Factory, type LiveEvent, type Machine, type Route as R } from "../api";
import { C, fmtClock, inr } from "../theme";
import { useKeyed } from "./fx";
import { Label } from "./labels";
import { box, model, tint } from "./Life";
import { basePoint, roadPoint, shedCenter } from "./layout";

/** The technician's van, facing +x. */
const VAN = model(
  box(-0.06, 0.2, 0, 0.46, 0.2, 0.27, "#DDD6C6"),
  box(-0.1, 0.33, 0, 0.36, 0.08, 0.25, "#DDD6C6"),
  box(0.21, 0.16, 0, 0.12, 0.12, 0.26, "#DDD6C6"), // bonnet
  box(0.1, 0.32, 0, 0.09, 0.08, 0.235, "#26221F"), // windscreen
  box(-0.06, 0.19, 0, 0.462, 0.045, 0.274, "#C9581A"), // stripe
  box(0.272, 0.12, 0, 0.02, 0.05, 0.27, "#2A2724"), // bumpers
  box(-0.295, 0.12, 0, 0.02, 0.05, 0.27, "#2A2724"),
  ...[-0.09, 0.09].map((z) => box(-0.1, 0.4, z, 0.4, 0.012, 0.014, "#8E8B84")), // ladder on the roof
  ...[-0.24, -0.12, 0, 0.08].map((x) => box(x, 0.4, 0, 0.012, 0.012, 0.18, "#8E8B84")),
  ...[-0.19, 0.16].flatMap((x) =>
    [-0.125, 0.125].map((z) =>
      tint(
        new THREE.CylinderGeometry(0.062, 0.062, 0.045, 16).rotateX(Math.PI / 2).translate(x, 0.066, z),
        "#1C1A18",
      ),
    ),
  ),
);
const DRIVE_S = 1.9, // one leg, then a stop at the gate
  PAUSE_S = 0.9;
const LEG_S = 0.3; // seconds to draw one leg (legs draw one after another)
const OUT_LANE = -0.35,
  BACK_LANE = 0.4;

interface Stop {
  point: THREE.Vector3;
  label: string; // empty for the turning points
  num: number | null;
  hot: boolean;
}
export interface RoutePlan {
  stops: Stop[];
  path: THREE.CurvePath<THREE.Vector3>;
  at: number[]; // fraction of the path at each point
  born: number;
  drive: number | null;
}

export function useRoute(
  route: R | null,
  factories: Factory[],
  machines: Machine[],
  dayStart: string,
  reduced: boolean,
): RoutePlan | null {
  const key = `${route?.planned_at}|${route?.stops.join()}|${machines.map((m) => m.status + m.rupees_at_risk).join()}|${dayStart}`;
  const stops = useKeyed<Stop[]>(key, () => {
    if (!route || !route.legs.length) return [];
    const n = factories.length;
    const idx = Object.fromEntries(factories.map((f, i) => [f.id, i]));
    const base = basePoint(n);
    const out: Stop[] = [
      {
        point: base.clone().setZ(base.z + OUT_LANE),
        label: `${route.technician.split(" ")[0]} leaves base ${dayStart}`,
        num: null,
        hot: false,
      },
    ];
    let num = 0;
    route.legs.forEach((l) => {
      const m = machines.find((x) => x.id === l.machine);
      const gate = roadPoint(shedCenter(idx[l.factory] ?? 0, n).x, OUT_LANE);
      const risk = m && m.rupees_at_risk > 0 ? ` · ${inr(m.rupees_at_risk)}` : "";
      const text = `${m?.name ?? l.machine} · ${fmtClock(l.arrive)}${risk}`;
      const prev = out[out.length - 1];
      if (prev.num !== null && prev.point.distanceTo(gate) < 0.01) prev.label += `\n${text}`;
      else out.push({ point: gate, label: text, num: ++num, hot: m?.status === "early_match" });
    });
    const last = out[out.length - 1].point;
    out.push({ point: last.clone().setZ(base.z + BACK_LANE), label: "", num: null, hot: false });
    out.push({ point: base.clone().setZ(base.z + BACK_LANE), label: "", num: null, hot: false });
    return out;
  });

  const path = useMemo(() => {
    const cp = new THREE.CurvePath<THREE.Vector3>();
    for (let i = 1; i < stops.length; i++) cp.add(new THREE.LineCurve3(stops[i - 1].point, stops[i].point));
    return cp;
  }, [stops]);
  const at = useMemo(() => {
    if (stops.length < 2) return [];
    const L = path.getCurveLengths();
    const tot = L[L.length - 1] || 1;
    return [0, ...L.map((l) => l / tot)];
  }, [path, stops.length]);

  const id = `${route?.planned_at}|${route?.stops.join()}`;
  const [born, setBorn] = useState(() => performance.now() / 1000 - 99); // already drawn on first load
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    setBorn(performance.now() / 1000 - (reduced ? 99 : 0));
  }, [id, reduced]);
  const [drive, setDrive] = useState<number | null>(null);
  useEffect(
    () =>
      store.onEvent((e: LiveEvent) => {
        if (e.kind === "reply" && e.approved === true) setDrive(performance.now() / 1000);
        if (e.kind === "reset") setDrive(null);
      }),
    [],
  );
  return stops.length < 2 ? null : { stops, path, at, born, drive };
}

export function RouteLabels({
  plan,
  reduced,
  short = false,
}: {
  plan: RoutePlan;
  reduced: boolean;
  /** phones: the stop's number alone, so the labels never pile up on each other */
  short?: boolean;
}) {
  const legs = plan.stops.length - 1;
  const now = performance.now() / 1000;
  return (
    <>
      {plan.stops.map(
        (s, i) =>
          s.label &&
          !(short && s.num === null) && (
            <Label
              key={`${i}-${s.label}`}
              at={
                s.num === null
                  ? s.point
                      .clone()
                      .setY(0.05)
                      .add(new THREE.Vector3(1.6, 0, 1.5))
                  : s.point.clone().setY(0.35)
              }
            >
              <div
                className={`stop appear ${s.hot ? "stop-hot" : ""}`}
                style={{
                  // the base is at the left edge of the picture: its label runs to the right of it
                  ...(s.num === null && { position: "relative", left: "50%", paddingLeft: 8 }),
                  animationDelay: `${reduced ? 0 : Math.max(0, plan.born + plan.at[i] * LEG_S * legs - now)}s`,
                }}
              >
                {s.num !== null && <span className="stop-num mono">{s.num}</span>}
                {!short && (
                  <span className="mono" style={{ whiteSpace: "pre" }}>
                    {s.label}
                  </span>
                )}
              </div>
            </Label>
          ),
      )}
    </>
  );
}

/** The line, its soft edge, and the van. */
export const routeMaterials = (): THREE.Material[] => [
  new THREE.MeshBasicMaterial({ color: C.accent, toneMapped: false }),
  new THREE.MeshBasicMaterial({
    color: C.accent,
    transparent: true,
    opacity: 0.2,
    depthWrite: false,
    toneMapped: false,
  }),
  new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.5, metalness: 0.1 }),
];

export function RouteMesh({ plan, reduced }: { plan: RoutePlan; reduced: boolean }) {
  const { stops, path, at, born, drive } = plan;
  const legs = stops.length - 1;
  const [core, glow] = useMemo(
    () => [
      new THREE.TubeGeometry(path as unknown as THREE.Curve<THREE.Vector3>, 60 * legs, 0.045, 6, false),
      new THREE.TubeGeometry(path as unknown as THREE.Curve<THREE.Vector3>, 60 * legs, 0.16, 8, false),
    ],
    [path, legs],
  );
  useEffect(
    () => () => {
      core.dispose();
      glow.dispose();
    },
    [core, glow],
  );
  const [coreMat, glowMat, vanMat] = useMemo(routeMaterials, []);
  useEffect(() => () => [coreMat, glowMat, vanMat].forEach((m) => m.dispose()), [coreMat, glowMat, vanMat]);
  const marker = useRef<THREE.Group>(null);
  const numbered = stops.map((s, i) => (s.num !== null ? i : -1)).filter((i) => i >= 0);

  useFrame(() => {
    const now = performance.now() / 1000;
    const prog = reduced ? 1 : Math.min(1, (now - born) / (LEG_S * legs));
    for (const [g, radial] of [
      [core, 6],
      [glow, 8],
    ] as const) {
      const per = radial * 6;
      g.setDrawRange(0, Math.floor(prog * ((g.index?.count ?? 0) / per)) * per);
    }
    const mk = marker.current;
    if (!mk) return;
    // parked at base; after approval it drives to each stop in turn (pausing there) and stays at the last
    let u = 0;
    if (drive != null) {
      u = at[numbered[numbered.length - 1] ?? 0];
      if (!reduced) {
        let t = now - drive;
        let from = 0;
        for (const i of numbered) {
          const dur = DRIVE_S,
            pause = PAUSE_S;
          if (t < dur) {
            const k = t / dur;
            u = at[from] + (at[i] - at[from]) * k * k * (3 - 2 * k); // pulls away and brakes gently
            break;
          }
          t -= dur;
          if (t < pause) {
            u = at[i];
            break;
          }
          t -= pause;
          from = i;
        }
      }
    }
    mk.position.copy(path.getPointAt(Math.min(1, Math.max(0, u))));
  });

  return (
    <group>
      <mesh geometry={glow} material={glowMat} renderOrder={1} />
      <mesh geometry={core} material={coreMat} />
      <instancedMesh
        args={[undefined, undefined, Math.max(1, numbered.length)]}
        ref={(mesh) => {
          if (!mesh) return;
          numbered.forEach((si, k) => {
            const pt = stops[si].point;
            mesh.setMatrixAt(
              k,
              new THREE.Matrix4().compose(
                new THREE.Vector3(pt.x, 0.06, pt.z),
                new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2),
                new THREE.Vector3(1, 1, 1),
              ),
            );
          });
          mesh.count = numbered.length;
          mesh.instanceMatrix.needsUpdate = true;
          mesh.computeBoundingSphere();
        }}
      >
        <circleGeometry args={[0.26, 24]} />
        <meshBasicMaterial color={C.accent} toneMapped={false} />
      </instancedMesh>
      <group ref={marker}>
        <mesh geometry={VAN} material={vanMat} castShadow dispose={null} />
      </group>
    </group>
  );
}
