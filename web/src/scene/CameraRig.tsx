// Camera: an establishing swoop on load, then 1.15 s eased, gently arcing flights between views, then a slow sway (around the estate, or a little either side
// of a focused machine; the factory never spins). Left drag rotates, right drag pans, the wheel zooms; any
// drag pauses the sway and it eases back to the framed view after 8 s idle.
import { useEffect, useMemo, useRef } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";
import type { OrbitControls as OC } from "three-stdlib";
import { MAX_DT } from "./rig";

const FLY_S = 1.15;
const INTRO_S = 3.6; // the first flight: an establishing swoop down onto the estate
const IDLE_S = 8;
const SWAY = 0.1; // radians either side of the framed view
const SWAY_PERIOD = 60; // seconds
const MACHINE_SWAY = 0.35; // a focused machine is looked at from a gently changing angle, never spun around
const MACHINE_PERIOD = 40;

export type View =
  { kind: "cluster" } | { kind: "shed"; factory: string } | { kind: "machine"; id: string; close?: boolean };
export interface Goal {
  pos: THREE.Vector3;
  target: THREE.Vector3;
}

const UP = new THREE.Vector3(0, 1, 0);
const _want = new THREE.Vector3();
const easeInOut = (u: number) => (u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2);

export function CameraRig({
  goal,
  view,
  reduced,
  resumed = false,
}: {
  goal: Goal;
  view: View;
  reduced: boolean;
  /** the view was rebuilt after the graphics card dropped it: carry on, without the opening swoop */
  resumed?: boolean;
}) {
  const { camera, controls } = useThree() as unknown as {
    camera: THREE.PerspectiveCamera;
    controls: OC | null;
  };
  const fly = useRef<{ t: number; p0: THREE.Vector3; q0: THREE.Vector3 } | null>(null);
  const user = useRef<{ until: number; active: boolean }>({ until: -1, active: false });
  const phase = useRef(0); // orbit time accumulated while not paused
  const key = useMemo(() => JSON.stringify(view), [view]);
  const intro = useRef(!resumed);
  const introFrom = useRef(false);
  const opened = useRef(key);

  useEffect(() => {
    if (key !== opened.current) intro.current = false; // picked something mid-swoop: go straight there
    fly.current = null; // start a flight on the next frame, from wherever the camera is
    phase.current = 0;
    user.current = { until: -1, active: false };
  }, [key, goal]);
  useEffect(() => {
    if (!controls) return;
    controls.autoRotate = false;
    const start = () => {
      user.current = { until: Infinity, active: true };
    };
    const end = () => {
      user.current = { until: performance.now() / 1000 + IDLE_S, active: false };
    };
    controls.addEventListener("start", start);
    controls.addEventListener("end", end);
    return () => {
      controls.removeEventListener("start", start);
      controls.removeEventListener("end", end);
    };
  }, [controls]);

  useFrame((_, raw) => {
    if (!controls) return;
    // flights run on their own clock, in steps no longer than this: a slow frame makes one a little longer
    // instead of making the camera jump
    const dt = Math.min(raw, MAX_DT);
    const now = performance.now() / 1000;
    const u = user.current;
    if (u.active || now < u.until) return; // the user is looking around
    if (u.until > 0) {
      u.until = -1; // idle again: fly back to the framed view
      fly.current = null;
      phase.current = 0;
    }
    if (!reduced) phase.current += dt;
    const angle =
      view.kind === "machine"
        ? MACHINE_SWAY * Math.sin((phase.current / MACHINE_PERIOD) * 2 * Math.PI)
        : SWAY * Math.sin((phase.current / SWAY_PERIOD) * 2 * Math.PI);
    const want = _want
      .copy(goal.pos)
      .sub(goal.target)
      .applyAxisAngle(UP, reduced ? 0 : angle)
      .add(goal.target);
    if (fly.current === null) {
      if (intro.current && !introFrom.current && !reduced) {
        // start high and off to one side, then swoop down onto the framed view (once: a goal that changes
        // mid-swoop, e.g. the column measuring itself, carries on from where the camera is)
        const off0 = want.clone().sub(goal.target).applyAxisAngle(UP, -0.9);
        camera.position
          .copy(goal.target)
          .addScaledVector(off0, 1.55)
          .add(new THREE.Vector3(0, 6, 0));
        introFrom.current = true;
      }
      fly.current = { t: 0, p0: camera.position.clone(), q0: controls.target.clone() };
    }
    const f = fly.current;
    const dur = intro.current ? INTRO_S : FLY_S;
    f.t += dt;
    const k = Math.min(1, f.t / dur);
    const e = reduced ? 1 : easeInOut(k);
    if (k >= 1) intro.current = false;
    camera.position.lerpVectors(f.p0, want, e);
    // a flight between views rises in a gentle arc instead of sliding straight through the sheds
    if (!reduced && !intro.current) camera.position.y += Math.sin(Math.PI * e) * f.p0.distanceTo(want) * 0.18;
    controls.target.lerpVectors(f.q0, goal.target, e);
    controls.update();
  });
  return null;
}
