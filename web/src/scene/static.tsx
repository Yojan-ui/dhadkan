// Static scenery as one instanced mesh per geometry: a list of boxes / cylinders with a colour each.
// Written once (no per-frame work); used by the buildings, utilities and floor markings.
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { occluders } from "./labels";

export interface Piece {
  p: [number, number, number];
  s: [number, number, number];
  r?: [number, number, number];
  c: string;
}

const _q = new THREE.Quaternion();
const _e = new THREE.Euler();
const _p = new THREE.Vector3();
const _s = new THREE.Vector3();
export function pieceMatrix(pc: Piece, out = new THREE.Matrix4()) {
  _q.setFromEuler(_e.set(...(pc.r ?? [0, 0, 0])));
  return out.compose(_p.set(...pc.p), _q, _s.set(...pc.s));
}

export const UNIT_BOX = new THREE.BoxGeometry(1, 1, 1);
export const UNIT_CYL = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
export const UNIT_CONE = new THREE.CylinderGeometry(0.5, 0.12, 1, 20); // a hopper: wide at the top

export function Static({
  items,
  geo = UNIT_BOX,
  material,
  shadows = true,
  occlude = false,
}: {
  items: Piece[];
  geo?: THREE.BufferGeometry;
  material: THREE.Material;
  shadows?: boolean;
  occlude?: boolean;
}) {
  const ref = useRef<THREE.InstancedMesh>(null);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const col = useMemo(() => new THREE.Color(), []);
  useLayoutEffect(() => {
    const m = ref.current;
    if (!m) return;
    items.forEach((it, i) => {
      m.setMatrixAt(i, pieceMatrix(it, tmp));
      m.setColorAt(i, col.set(it.c));
    });
    m.count = items.length;
    m.instanceMatrix.needsUpdate = true;
    if (m.instanceColor) m.instanceColor.needsUpdate = true;
    m.computeBoundingSphere();
    m.computeBoundingBox();
  }, [items, tmp, col]);
  useEffect(() => {
    const m = ref.current;
    if (!m || !occlude) return;
    occluders.add(m);
    return () => {
      occluders.delete(m);
    };
  }, [occlude]);
  return (
    <instancedMesh
      ref={ref}
      args={[geo, material, Math.max(1, items.length)]}
      castShadow={shadows}
      receiveShadow={shadows}
    />
  );
}
