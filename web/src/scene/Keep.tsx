// Three things that keep the 3D view from freezing, stuttering or going dark:
//  Warm   prepares the shaders of pieces that only turn up later (the technician's route, the arcs between
//         sheds) while the page loads, so nothing has to be compiled at the moment of an alert.
//  Guard  browsers can take the graphics card away from a page (a sleeping laptop, a driver reset, too many
//         3D tabs). The canvas then stays black for good. This asks for the view to be built again instead.
//  Pace   draws the pictures evenly spaced (scene/pace.ts). Its Canvas needs frameloop="never".
import { useEffect, useMemo } from "react";
import { useThree } from "@react-three/fiber";
import type { EffectComposer } from "postprocessing";
import * as THREE from "three";
import { due } from "./pace";

/** One triangle with no size: drawn, so its shader is ready, but never seen. */
const NOTHING = (() => {
  const g = new THREE.BufferGeometry();
  for (const k of ["position", "normal", "color"])
    g.setAttribute(k, new THREE.BufferAttribute(new Float32Array(9), 3));
  g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(6), 2));
  return g;
})();

export function Warm({ materials, lite }: { materials: THREE.Material[]; lite: boolean }) {
  return (
    <>
      {materials.map((m) => (
        <mesh
          key={m.uuid}
          geometry={NOTHING}
          material={m}
          frustumCulled={false}
          castShadow={!lite && !m.transparent}
          dispose={null}
        />
      ))}
    </>
  );
}

/** The materials that `Warm` readies: the same settings as the route's and the arcs' own. */
export function useWarm(more: () => THREE.Material[]) {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const list = useMemo(more, []);
  useEffect(() => () => list.forEach((m) => m.dispose()), [list]);
  return list;
}

const TRIES = 3; // a card that keeps failing is left alone rather than rebuilt for ever
const TRIES_S = 60;
const lostAt: number[] = [];

export function Guard({ onLost }: { onLost: () => void }) {
  const gl = useThree((st) => st.gl);
  useEffect(() => {
    const el = gl.domElement;
    const lost = (e: Event) => {
      e.preventDefault();
      const now = performance.now() / 1000;
      while (lostAt.length && now - lostAt[0] > TRIES_S) lostAt.shift();
      if (lostAt.length >= TRIES) return;
      lostAt.push(now);
      onLost();
    };
    el.addEventListener("webglcontextlost", lost);
    return () => el.removeEventListener("webglcontextlost", lost);
  }, [gl, onLost]);
  return null;
}

export function Pace() {
  const advance = useThree((st) => st.advance);
  useEffect(() => {
    const start = performance.now();
    let last = -Infinity;
    let id = requestAnimationFrame(function beat(now) {
      id = requestAnimationFrame(beat);
      if (!due(now, last)) return;
      last = now;
      advance(Math.max(0, now - start) / 1000);
    });
    return () => cancelAnimationFrame(id);
  }, [advance]);
  return null;
}

/** Edge smoothing belongs to the drawn scene. The buffer the effects write to holds a finished picture, and smoothing
 * that again cost 1.5 ms a frame on an Apple M4 for nothing. */
export const plainOutput = (c: EffectComposer | null) => {
  const buffer = c?.outputBuffer;
  if (!buffer?.samples) return;
  buffer.samples = 0;
  buffer.dispose();
};

/** Left alone, the contact shadows draw every see-through piece twice more per frame, only to shade the floor under the
 * lamp light a little differently (1 ms a frame on the same computer). */
export const plainShadows = (
  p: { autoDetectTransparency: boolean; configuration: { transparencyAware: boolean } } | null,
) => {
  if (!p) return;
  p.autoDetectTransparency = false;
  p.configuration.transparencyAware = false;
};
