// Estate surroundings, for depth only (no data): a back row of warehouses with a few lit windows, a paved
// utility yard behind each shed, a compound wall at the back and in front of the road, a few trees, and
// street lamps.
import { useFrame } from "@react-three/fiber";
import { memo, useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { mergeGeometries, mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { ROAD, SHED, estateExtent, shedCenter } from "./layout";

interface B {
  p: [number, number, number];
  s: [number, number, number];
  c: string;
}

/** A tree crown: five rough clumps of leaves, darker below. */
const CROWN = (() => {
  const clumps: [number, number, number, number][] = [
    [0, 0.62, 0, 0.42],
    [0.26, 0.42, 0.1, 0.32],
    [-0.24, 0.45, 0.14, 0.33],
    [0.05, 0.42, -0.27, 0.32],
    [-0.02, 0.88, -0.03, 0.27],
  ];
  const g = mergeGeometries(
    clumps.map(([x, y, z, r], k) => {
      const ball = new THREE.IcosahedronGeometry(r, 3);
      ball.deleteAttribute("normal"); // shared corners, so the leaves shade softly instead of in flat facets
      ball.deleteAttribute("uv");
      const c = mergeVertices(ball);
      const v = c.attributes.position;
      for (let i = 0; i < v.count; i++) {
        const a = v.getX(i),
          b = v.getY(i),
          d = v.getZ(i);
        const bump = 1 + 0.13 * Math.sin(a * 23 + k) * Math.sin(b * 19 + 2 * k) * Math.sin(d * 21 - k);
        v.setXYZ(i, a * bump, b * bump * 0.88, d * bump);
      }
      c.computeVertexNormals();
      return c.translate(x, y, z);
    }),
    false,
  );
  const v = g.attributes.position;
  const col = new Float32Array(v.count * 3);
  for (let i = 0; i < v.count; i++)
    col.fill(0.45 + 0.6 * Math.min(1, Math.max(0, v.getY(i) - 0.1)), i * 3, i * 3 + 3);
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  return g;
})();

/** Memoised: it depends on the number of sheds alone, so nothing on the live stream touches it. */
export const Decor = memo(function Decor({ n }: { n: number }) {
  const ext = estateExtent(n);
  const { solid, glow, trees } = useMemo(() => {
    const solid: B[] = [];
    const glow: B[] = [];
    const backZ = -SHED.d / 2 - 11; // behind the utility yards, fading into the fog
    const widths = [7.5, 5.5, 8.5, 6, 7, 6.5];
    let x = ext.minX - 6;
    widths.forEach((w, i) => {
      const h = 1.4 + ((i * 37) % 5) * 0.18;
      solid.push({
        p: [x + w / 2, h / 2, backZ - (i % 2) * 1.4],
        s: [w, h, 3.6],
        c: i % 2 ? "#211F1C" : "#24221F",
      });
      solid.push({ p: [x + w / 2, h + 0.08, backZ - (i % 2) * 1.4], s: [w + 0.3, 0.16, 4.5], c: "#302D2A" });
      for (let k = 0; k < Math.floor(w / 1.6); k++)
        if ((i + k) % 4 === 0)
          glow.push({
            p: [x + 0.9 + k * 1.6, h * 0.6, backZ - (i % 2) * 1.4 + 2.11],
            s: [0.9, 0.26, 0.02],
            c: "#A88250",
          });
      x += w + 1.2;
    });
    // a paved yard behind each shed (the utilities stand on it) with a kerb, and a compound wall behind
    for (let fi = 0; fi < n; fi++) {
      const c = shedCenter(fi, n);
      solid.push({ p: [c.x, 0.015, -SHED.d / 2 - 1.35], s: [SHED.w + 0.4, 0.03, 2.5], c: "#2A2826" });
      solid.push({ p: [c.x, 0.05, -SHED.d / 2 - 2.62], s: [SHED.w + 0.4, 0.1, 0.06], c: "#403D39" });
    }
    const backWall = -SHED.d / 2 - 3.4;
    for (let wx = ext.minX - 2; wx < ext.maxX + 2; wx += 3.2)
      solid.push({ p: [wx + 1.5, 0.42, backWall], s: [3.0, 0.84, 0.16], c: "#2F2D29" });
    // trees between the sheds and along the back wall: a dark trunk and a rough crown
    const trees: [number, number, number][] = [];
    for (let fi = 0; fi < n - 1; fi++) {
      const x = (shedCenter(fi, n).x + shedCenter(fi + 1, n).x) / 2;
      trees.push([x, -SHED.d / 2 - 2.6, 1], [x, -0.6, 0.8]);
    }
    trees.push([ext.minX - 0.4, -SHED.d / 2 - 2.4, 1.1], [ext.maxX + 0.6, -SHED.d / 2 - 2.8, 0.9]);
    for (const [x, z, k] of trees) {
      solid.push({ p: [x, 0.35 * k, z], s: [0.12, 0.7 * k, 0.12], c: "#3A3027" });
    }
    const wallZ = ROAD.z + ROAD.w / 2 + 1.3;
    for (let wx = ext.minX - 4; wx < ext.maxX + 4; wx += 4.2)
      solid.push({ p: [wx + 1.9, 0.32, wallZ], s: [3.8, 0.64, 0.22], c: "#302E2A" });
    return { solid, glow, trees };
  }, [ext.minX, ext.maxX, n]);

  const solidRef = useRef<THREE.InstancedMesh>(null);
  const glowRef = useRef<THREE.InstancedMesh>(null);
  const treeRef = useRef<THREE.InstancedMesh>(null);
  useLayoutEffect(() => {
    const m4 = new THREE.Matrix4(),
      q = new THREE.Quaternion();
    for (const [m, list] of [
      [solidRef.current, solid],
      [glowRef.current, glow],
    ] as const) {
      if (!m) continue;
      list.forEach((b, i) => {
        m.setMatrixAt(i, m4.compose(new THREE.Vector3(...b.p), q, new THREE.Vector3(...b.s)));
        m.setColorAt(i, new THREE.Color(b.c));
      });
      m.computeBoundingSphere();
    }
    trees.forEach(([x, z, k], i) => {
      q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), i * 1.9);
      treeRef.current?.setMatrixAt(
        i,
        m4.compose(new THREE.Vector3(x, 0.42 * k, z), q, new THREE.Vector3(k, k, k)),
      );
    });
    treeRef.current?.computeBoundingSphere();
  }, [solid, glow, trees]);
  return (
    <group>
      <instancedMesh ref={solidRef} args={[undefined, undefined, solid.length]} castShadow receiveShadow>
        <boxGeometry />
        <meshStandardMaterial roughness={0.9} metalness={0.05} />
      </instancedMesh>
      <instancedMesh ref={glowRef} args={[undefined, undefined, glow.length]}>
        <boxGeometry />
        <meshBasicMaterial toneMapped={false} />
      </instancedMesh>
      <instancedMesh
        ref={treeRef}
        args={[CROWN, undefined, trees.length]}
        castShadow
        receiveShadow
        dispose={null}
      >
        <meshStandardMaterial color="#4A5F41" vertexColors roughness={0.95} />
      </instancedMesh>
    </group>
  );
});

const box = (w: number, h: number, d: number, x: number, y: number, z: number, color: string) => {
  const g = new THREE.BoxGeometry(w, h, d).translate(x, y, z);
  const c = new THREE.Color(color);
  const n = g.attributes.position.count;
  const col = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) c.toArray(col, i * 3);
  return g.setAttribute("color", new THREE.BufferAttribute(col, 3));
};

/** Street lamps along the road, one mesh. They fold away with the roofs: in a close view a lamp stood between the
 * camera and the machine. */
export const Lamps = memo(function Lamps({
  n,
  show,
  reduced,
}: {
  n: number;
  show: boolean;
  reduced: boolean;
}) {
  const ext = estateExtent(n);
  const mesh = useRef<THREE.Mesh>(null);
  const geo = useMemo(() => {
    const z = ROAD.z - ROAD.w / 2;
    const parts: THREE.BufferGeometry[] = [];
    for (let x = ext.minX + 1; x < ext.maxX; x += 7)
      parts.push(
        box(0.08, 3.2, 0.08, x, 1.6, z - 0.35, "#403D38"), // post
        box(0.1, 0.06, 0.7, x, 3.18, z - 0.05, "#403D38"), // arm
        box(0.24, 0.07, 0.42, x, 3.17, z + 0.3, "#403D38"), // housing
        box(0.18, 0.03, 0.34, x, 3.125, z + 0.3, "#FFD9A0"), // light, seen from below
      );
    return mergeGeometries(parts, false);
  }, [ext.minX, ext.maxX]);
  useFrame((_, dt) => {
    const m = mesh.current;
    if (!m) return;
    const to = show ? 1 : 0;
    const left = to - m.scale.y;
    if (left === 0) return;
    m.scale.y =
      reduced || Math.abs(left) < 0.004 ? to : m.scale.y + left * (1 - Math.exp(-Math.min(dt, 0.05) * 9));
    m.visible = m.scale.y > 0;
  });
  return (
    <mesh ref={mesh} geometry={geo} castShadow receiveShadow>
      <meshStandardMaterial vertexColors roughness={0.9} metalness={0.05} />
    </mesh>
  );
});
