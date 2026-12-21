// DOM labels pinned to 3D points. Labels live in the normal React tree (an overlay clipped to the
// scene column, so they never cover the side panels); one projector inside the canvas moves them
// each frame by writing a transform straight to the element. Labels marked `occlude` fade out when
// part of the estate stands between the camera and their anchor, but only once it has stayed in the way
// (or out of it) for about a second: thin pipes and beams sweeping past as the camera drifts used to switch
// labels off and on many times a second, which looked like flicker.
import { useLayoutEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";

interface Anchor {
  p: THREE.Vector3;
  el: HTMLElement;
  occlude: boolean;
  hidden: boolean;
  /** consecutive occlusion checks that disagreed with `hidden` */
  flip: number;
  out: boolean;
}
const anchors = new Map<object, Anchor>();
/** Meshes that can hide labels (registered by the scene). */
export const occluders = new Set<THREE.Object3D>();

export function Label({
  at,
  children,
  className = "",
  style,
  occlude = false,
}: {
  at: THREE.Vector3 | [number, number, number];
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
  occlude?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [x, y, z] = Array.isArray(at) ? at : at.toArray();
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const key = {};
    anchors.set(key, { p: new THREE.Vector3(x, y, z), el, occlude, hidden: false, flip: 0, out: true });
    return () => {
      anchors.delete(key);
    };
  }, [x, y, z, occlude]);
  return (
    <div ref={ref} className={`pin ${className}`} style={{ ...style, visibility: "hidden" }}>
      {children}
    </div>
  );
}

const FLIP_CHECKS = 15; // ~1 s at 60 fps (a check every 4th frame)

export function LabelProjector() {
  const { camera, size } = useThree();
  const v = useRef(new THREE.Vector3()).current;
  const ray = useRef(new THREE.Raycaster()).current;
  const frame = useRef(0);
  useFrame(() => {
    const check = frame.current++ % 4 === 0; // occlusion every 4th frame is plenty
    for (const a of anchors.values()) {
      v.copy(a.p).project(camera);
      // a margin either way: a label sitting on the edge as the camera drifts would otherwise blink in and out
      const edge = Math.max(Math.abs(v.x), Math.abs(v.y));
      const off = v.z > 1 || edge > (a.out ? 1.08 : 1.2);
      if (off !== a.out) {
        a.out = off;
        a.el.style.visibility = off ? "hidden" : "visible";
      }
      if (off) continue;
      a.el.style.transform = `translate(${((v.x + 1) / 2) * size.width}px, ${((1 - v.y) / 2) * size.height}px) translate(-50%, -100%)`;
      if (a.occlude && check && occluders.size) {
        const dir = a.p.clone().sub(camera.position);
        const dist = dir.length();
        ray.set(camera.position, dir.normalize());
        ray.far = dist - 0.3;
        const blocked = ray.intersectObjects([...occluders], false).length > 0;
        a.flip = blocked === a.hidden ? 0 : a.flip + 1;
        if (a.flip >= FLIP_CHECKS) {
          a.hidden = blocked;
          a.flip = 0;
          a.el.style.opacity = a.hidden ? "0" : "1";
        }
      }
    }
  });
  return null;
}
