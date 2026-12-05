// Life on the floor, kept subtle and all instanced: two or three low-poly workers per shed who stand at
// their machines and shift their weight, and a forklift that drives slowly up and down the walkway. In Demo
// mode the worker nearest a machine in alarm walks over (by the walkway) and stands by it. People are
// illustration, not data. With reduced motion nobody moves: the workers stand at their places, the forklift
// is parked.
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Machine } from "../api";
import { SHED, shedCenter } from "./layout";
import { UNIT_BOX, UNIT_CYL } from "./static";

const PER_SHED = 3;
const WALK = 0.7; // m/s
const SHIRTS = ["#5A6470", "#6D6253", "#4F5A55", "#615A66"];
const SKIN = "#8E6B52";
const HELMET = "#8C7A3A"; // muted safety yellow
const TROUSER = "#2E3136";

interface Worker {
  fi: number;
  home: THREE.Vector3;
  face: number; // heading at home (radians about y)
  p: THREE.Vector3;
  heading: number;
  path: THREE.Vector3[];
  target: string | null;
  phase: number;
}

/** Where a worker stands to tend a machine: on its walkway side. */
function standAt(p: THREE.Vector3, c: THREE.Vector3, k: number) {
  const side = p.z < c.z ? 1 : -1;
  return {
    at: new THREE.Vector3(p.x + 0.35 - k * 0.15, 0.12, p.z + side * 0.9),
    face: side > 0 ? Math.PI : 0,
  };
}

// a worker's parts, relative to the feet, facing +z: [kind, x, y, z, sx, sy, sz, colour, swing]
type PartDef = [0 | 1, number, number, number, number, number, number, string, number];
const BODY: PartDef[] = [
  [0, -0.07, 0.22, 0, 0.09, 0.44, 0.1, TROUSER, 1], // legs swing in opposite phase
  [0, 0.07, 0.22, 0, 0.09, 0.44, 0.1, TROUSER, -1],
  [0, 0, 0.66, 0, 0.3, 0.46, 0.17, "shirt", 0],
  [0, -0.19, 0.66, 0, 0.07, 0.42, 0.08, "shirt", -0.6],
  [0, 0.19, 0.66, 0, 0.07, 0.42, 0.08, "shirt", 0.6],
  [1, 0, 1.0, 0, 0.17, 0.2, 0.17, SKIN, 0],
  [1, 0, 1.12, 0, 0.21, 0.07, 0.21, HELMET, 0],
];
// the forklift, relative to its centre, facing +x
const FORK: PartDef[] = [
  [0, 0, 0.3, 0, 0.9, 0.32, 0.56, "#5C5545", 0], // body
  [0, -0.38, 0.42, 0, 0.18, 0.4, 0.54, "#3A3B3D", 0], // counterweight
  [0, -0.05, 0.85, 0, 0.5, 0.04, 0.5, "#2C2D30", 0], // overhead guard
  [0, -0.28, 0.66, 0.22, 0.04, 0.4, 0.04, "#2C2D30", 0],
  [0, -0.28, 0.66, -0.22, 0.04, 0.4, 0.04, "#2C2D30", 0],
  [0, 0.48, 0.7, 0.16, 0.05, 1.1, 0.05, "#3F4247", 0], // mast
  [0, 0.48, 0.7, -0.16, 0.05, 1.1, 0.05, "#3F4247", 0],
  [0, 0.68, 0.12, 0.12, 0.4, 0.03, 0.06, "#3F4247", 2], // forks (lift)
  [0, 0.68, 0.12, -0.12, 0.4, 0.03, 0.06, "#3F4247", 2],
  [0, 0.68, 0.22, 0, 0.38, 0.14, 0.34, "#6B5A43", 2], // a crate on the forks
  [1, 0.3, 0.1, 0.27, 0.2, 0.08, 0.2, "#1C1D1F", 3], // wheels (axis turned in the matrix)
  [1, 0.3, 0.1, -0.27, 0.2, 0.08, 0.2, "#1C1D1F", 3],
  [1, -0.3, 0.1, 0.27, 0.18, 0.08, 0.18, "#1C1D1F", 3],
  [1, -0.3, 0.1, -0.27, 0.18, 0.08, 0.18, "#1C1D1F", 3],
];

export function Life({
  factories,
  machines,
  pos,
  demoOn,
  reduced,
  hidden,
}: {
  factories: Factory[];
  machines: Machine[];
  pos: Record<string, THREE.Vector3>;
  demoOn: boolean;
  reduced: boolean;
  hidden: boolean;
}) {
  const n = factories.length;
  const boxes = useRef<THREE.InstancedMesh>(null);
  const cyls = useRef<THREE.InstancedMesh>(null);
  const workers = useRef<Worker[]>([]);
  const posKey = Object.keys(pos).join();

  useEffect(() => {
    const out: Worker[] = [];
    factories.forEach((f, fi) => {
      const c = shedCenter(fi, n);
      machines
        .filter((m) => m.factory === f.id && pos[m.id])
        .slice(0, PER_SHED)
        .forEach((m, k) => {
          const s = standAt(pos[m.id], c, k);
          out.push({
            fi,
            home: s.at,
            face: s.face,
            p: s.at.clone(),
            heading: s.face,
            path: [],
            target: null,
            phase: k * 1.7 + fi,
          });
        });
    });
    workers.current = out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [factories, n, posKey]);

  const counts = useMemo(() => {
    const per = { box: BODY.filter((p) => p[0] === 0).length, cyl: BODY.filter((p) => p[0] === 1).length };
    const fork = { box: FORK.filter((p) => p[0] === 0).length, cyl: FORK.filter((p) => p[0] === 1).length };
    return {
      per,
      fork,
      box: per.box * PER_SHED * n + fork.box * n,
      cyl: per.cyl * PER_SHED * n + fork.cyl * n,
    };
  }, [n]);

  const mat = useMemo(() => new THREE.MeshStandardMaterial({ roughness: 0.8, metalness: 0.1 }), []);
  useEffect(() => () => mat.dispose(), [mat]);
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const loc = useMemo(() => new THREE.Matrix4(), []);
  const q = useMemo(() => new THREE.Quaternion(), []);
  const q2 = useMemo(() => new THREE.Quaternion(), []);
  const v = useMemo(() => new THREE.Vector3(), []);
  const s = useMemo(() => new THREE.Vector3(), []);
  const col = useMemo(() => new THREE.Color(), []);
  const Y = useMemo(() => new THREE.Vector3(0, 1, 0), []);
  const X = useMemo(() => new THREE.Vector3(1, 0, 0), []);
  const ZX = useMemo(
    () => new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2),
    [],
  );
  const painted = useRef(false);

  useFrame(({ clock }, dt) => {
    const b = boxes.current,
      cy = cyls.current;
    if (!b || !cy) return;
    b.visible = cy.visible = !hidden;
    const t = reduced ? 0 : clock.elapsedTime;
    let bi = 0,
      ci = 0;
    const put = (def: PartDef, base: THREE.Matrix4, swing: number, lift: number, shirt: string) => {
      const [kind, x, y, z, sx, sy, sz, c, sw] = def;
      q.identity();
      if (sw === 1 || sw === -1 || sw === 0.6 || sw === -0.6) q.setFromAxisAngle(X, swing * sw);
      if (sw === 3) q.copy(ZX);
      const yy = sw === 2 ? y + lift : y;
      // swing about the hip / shoulder: pivot at the top of the limb
      const pivot = sw !== 0 && sw !== 2 && sw !== 3 ? sy / 2 : 0;
      v.set(0, -pivot, 0)
        .applyQuaternion(q)
        .add(s.set(x, yy + pivot, z));
      loc.compose(v, q, s.set(sx, sy, sz));
      tmp.multiplyMatrices(base, loc);
      const mesh = kind === 0 ? b : cy;
      const i = kind === 0 ? bi++ : ci++;
      mesh.setMatrixAt(i, tmp);
      if (!painted.current) mesh.setColorAt(i, col.set(c === "shirt" ? shirt : c));
    };

    // workers: in Demo mode the nearest one walks to a machine in alarm in the same shed
    const alarm = demoOn
      ? machines.filter((m) => (m.status === "alarm" || m.status === "early_match") && pos[m.id])
      : [];
    workers.current.forEach((w, wi) => {
      const fid = factories[w.fi]?.id;
      const hot = alarm.find((m) => m.factory === fid);
      const mine =
        hot &&
        workers.current
          .filter((o) => o.fi === w.fi)
          .sort((a, z) => a.home.distanceTo(pos[hot.id]) - z.home.distanceTo(pos[hot.id]))[0] === w;
      const want = mine && hot ? hot.id : null;
      if (want !== w.target) {
        w.target = want;
        const c = shedCenter(w.fi, n);
        const goal = want ? standAt(pos[want], c, 0).at.add(new THREE.Vector3(-0.5, 0, 0)) : w.home;
        const lane = c.z + 0.02; // the walkway
        w.path = [new THREE.Vector3(w.p.x, 0.12, lane), new THREE.Vector3(goal.x, 0.12, lane), goal.clone()];
      }
      let moving = false;
      if (!reduced && w.path.length) {
        const to = w.path[0];
        const d = to.clone().sub(w.p);
        const dist = d.length();
        if (dist < 0.03) w.path.shift();
        else {
          const step = Math.min(dist, WALK * dt);
          w.p.addScaledVector(d.normalize(), step);
          const h = Math.atan2(d.x, d.z);
          w.heading += (((h - w.heading + Math.PI * 3) % (Math.PI * 2)) - Math.PI) * Math.min(1, dt * 8);
          moving = true;
        }
      }
      if (reduced && w.path.length) {
        w.p.copy(w.path[w.path.length - 1]);
        w.path = [];
      }
      if (!moving && !w.path.length) {
        const face = w.target ? Math.atan2(pos[w.target].x - w.p.x, pos[w.target].z - w.p.z) : w.face;
        w.heading += (((face - w.heading + Math.PI * 3) % (Math.PI * 2)) - Math.PI) * Math.min(1, dt * 3);
      }
      if (moving) w.phase += dt * 7;
      const swing = moving ? Math.sin(w.phase) * 0.6 : 0;
      const sway = reduced ? 0 : moving ? 0 : Math.sin(t * 0.7 + wi) * 0.04;
      q2.setFromAxisAngle(Y, w.heading + sway);
      const base = new THREE.Matrix4().compose(w.p, q2, s.set(1, 1, 1));
      const shirt = SHIRTS[wi % SHIRTS.length];
      for (const def of BODY) put(def, base, swing, 0, shirt);
    });
    // fill unused worker slots (a shed with fewer machines) with nothing
    const wantBox = counts.per.box * PER_SHED * n,
      wantCyl = counts.per.cyl * PER_SHED * n;
    while (bi < wantBox) b.setMatrixAt(bi++, loc.makeScale(0, 0, 0));
    while (ci < wantCyl) cy.setMatrixAt(ci++, loc.makeScale(0, 0, 0));

    // forklifts: up and down the walkway, turning at the ends; the forks lift a little at each end
    factories.forEach((_, fi) => {
      const c = shedCenter(fi, n);
      const span = SHED.w / 2 - 1.4;
      const u = t * 0.09 + fi * 2.1;
      const x = span * Math.sin(u);
      const dir = Math.cos(u) >= 0 ? 0 : Math.PI;
      const lift = reduced ? 0 : 0.25 * Math.max(0, Math.abs(Math.sin(u)) - 0.9) * 10;
      q2.setFromAxisAngle(Y, dir);
      const base = new THREE.Matrix4().compose(v.set(c.x + x, 0.12, c.z + 0.02), q2, s.set(1, 1, 1));
      const keep = base.clone();
      for (const def of FORK) put(def, keep, 0, lift, "");
    });
    b.count = bi;
    cy.count = ci;
    b.instanceMatrix.needsUpdate = cy.instanceMatrix.needsUpdate = true;
    if (!painted.current && workers.current.length) {
      if (b.instanceColor) b.instanceColor.needsUpdate = true;
      if (cy.instanceColor) cy.instanceColor.needsUpdate = true;
      painted.current = true;
    }
  });

  return (
    <group>
      <instancedMesh
        ref={boxes}
        args={[UNIT_BOX, mat, Math.max(1, counts.box)]}
        castShadow
        frustumCulled={false}
      />
      <instancedMesh
        ref={cyls}
        args={[UNIT_CYL, mat, Math.max(1, counts.cyl)]}
        castShadow
        frustumCulled={false}
      />
    </group>
  );
}
