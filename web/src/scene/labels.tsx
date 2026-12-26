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
  /** where it was last drawn (px) */
  x: number;
  y: number;
}
const anchors = new Map<object, Anchor>();
/** Solid boxes that can hide labels (walls, machines, tanks), registered by the scene. Testing a few dozen boxes
 * costs nothing; tracing a ray against every bolt and beam on the floor was a small stutter four times a second. */
export const solids = new Map<object, THREE.Box3[]>();
const _hit = new THREE.Vector3();
function blocked(ray: THREE.Ray, reach: number) {
  for (const boxes of solids.values())
    for (const b of boxes) {
      if (b.containsPoint(ray.origin)) continue;
      const p = ray.intersectBox(b, _hit);
      if (p && p.distanceToSquared(ray.origin) < reach * reach) return true;
    }
  return false;
}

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
    anchors.set(key, {
      p: new THREE.Vector3(x, y, z),
      el,
      occlude,
      hidden: false,
      flip: 0,
      out: true,
      x: NaN,
      y: NaN,
    });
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
  const ray = useRef(new THREE.Ray()).current;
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
      const x = ((v.x + 1) / 2) * size.width,
        y = ((1 - v.y) / 2) * size.height;
      if (!(Math.abs(x - a.x) < 0.05 && Math.abs(y - a.y) < 0.05)) {
        a.x = x;
        a.y = y;
        a.el.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px) translate(-50%, -100%)`;
      }
      if (a.occlude && check && solids.size) {
        const dist = camera.position.distanceTo(a.p);
        ray.origin.copy(camera.position);
        ray.direction.subVectors(a.p, camera.position).divideScalar(dist);
        const behind = blocked(ray, dist - 0.3);
        a.flip = behind === a.hidden ? 0 : a.flip + 1;
        if (a.flip >= FLIP_CHECKS) {
          a.hidden = behind;
          a.flip = 0;
          a.el.style.opacity = a.hidden ? "0" : "1";
          a.el.classList.toggle("pin-gone", a.hidden); // a tag nobody can see must not catch a tap
        }
      }
    }
  });
  return null;
}
