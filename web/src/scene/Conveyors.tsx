// One conveyor per bay along its back wall: steel frame and legs, idler rollers that turn, a rubber belt whose
// surface moves, a hood at each end, and goods riding from one hood to the other (flour sacks in a flour mill,
// crates elsewhere), so nothing appears or vanishes in the open. It is scenery that obeys the data: a bay's
// conveyor runs only while at least one of its machines is reported running, and coasts to a stop otherwise.
import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { Factory, Machine } from "../api";
import { isRunning } from "../theme";
import { useKeyed } from "./fx";
import { GEO, machineMaterial, plankMaterial } from "./geo";
import { SHED, partMatrix, shedCenter, type Geo } from "./layout";
import {
  MAX_DT,
  disposeMesh,
  rigMesh,
  rigPars,
  rigged,
  slots,
  type Item,
  type Motion,
  type Rig,
} from "./rig";

const Z = -SHED.d / 2 + 0.42; // just inside the back wall
const X0 = -SHED.w / 2 + 0.55,
  X1 = SHED.w / 2 - 0.55;
const LEN = X1 - X0;
const H = 0.42; // belt height
const W = 0.34; // belt width
const ITEMS = 6;
const SPEED = 0.32; // m/s on screen
const ROLLER = 0.05; // radius
const SLATS = 28;
const HOOD = 0.42;
const Q = Math.PI / 2;

/** The belt: lit rubber with raised slats that travel (slot run.w = how far it has gone, 0..1 of its length). */
function beltMaterial(rig: Rig) {
  const m = new THREE.MeshStandardMaterial({ color: "#1d1c1b", roughness: 0.8, metalness: 0 });
  m.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, rig.uniforms);
    sh.vertexShader = sh.vertexShader
      .replace(
        "#include <common>",
        `#include <common>\n${rigPars(rig.size)}\nattribute float aSlot; varying float vAlong;`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>\nvAlong = (uv.x - uRigRun[int(aSlot + 0.5)].w) * ${SLATS.toFixed(1)};`,
      );
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vAlong;")
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         float w = fwidth(vAlong);                              // soft edges: hard slat edges shimmer
         float slat = 1.0 - smoothstep(0.07 - w, 0.07 + w, abs(fract(vAlong) - 0.5));
         diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.11, 0.105, 0.1), slat);`,
      );
  };
  m.customProgramCacheKey = () => `dk-conveyor${rig.size}`;
  return m;
}

export function Conveyors({
  factories,
  machines,
  reduced,
  rig,
  lite,
}: {
  factories: Factory[];
  machines: Machine[];
  reduced: boolean;
  rig: Rig;
  lite: boolean;
}) {
  const n = factories.length;
  const at = slots(machines.length, n);
  const kinds = factories
    .map((f) => (machines.some((m) => m.factory === f.id && m.shape === "mill") ? "sack" : "crate"))
    .join();

  const built = useKeyed(`${lite}|${rig.size}|${machines.length}|${kinds}`, () => {
    const by = new Map<Geo, Item[]>();
    factories.forEach((_, fi) => {
      const c = shedCenter(fi, n);
      const slot = at.line(fi);
      const add = (
        g: Geo,
        p: [number, number, number],
        s: [number, number, number],
        col: string,
        r?: [number, number, number],
        surf: [number, number] = [0.5, 0.55],
        mo?: Motion,
      ) => {
        const it: Item = {
          m: partMatrix(c, { p, s, r }),
          color: new THREE.Color(col),
          surf,
          slot,
          base: c,
          mo,
        };
        const l = by.get(g);
        if (l) l.push(it);
        else by.set(g, [it]);
      };
      const mid = (X0 + X1) / 2;
      for (const dz of [-W / 2 - 0.02, W / 2 + 0.02]) {
        add("box", [mid, H - 0.03, Z + dz], [LEN + 0.1, 0.09, 0.03], "#4C4944"); // side rails
        add("box", [mid, H + 0.02, Z + dz], [LEN + 0.1, 0.012, 0.05], "#4C4944");
      }
      for (let k = 0; k <= 4; k++) {
        const x = X0 + 0.1 + (k * (LEN - 0.15)) / 4;
        for (const dz of [-W / 2, W / 2])
          add("box", [x, (H - 0.08) / 2 + 0.12, Z + dz], [0.05, H - 0.08, 0.05], "#45423D");
        add("box", [x, 0.24, Z], [0.03, 0.03, W], "#45423D");
      }
      // idler rollers under the belt, and a drum at each end
      const rollers = lite ? 2 : 15;
      for (let k = 0; k < rollers; k++) {
        const x = X0 + (k * LEN) / (rollers - 1);
        const end = k === 0 || k === rollers - 1;
        add(
          end ? "coupling" : "cyl",
          [x, H - 0.03, Z],
          [ROLLER * 2, W + 0.02, ROLLER * 2],
          "#8E8B84",
          [Q, 0, 0],
          [0.45, 0.8],
          { k: "spin", axis: "z", at: [x, H - 0.03, Z], rate: 1 },
        );
      }
      for (const x of [X0 - 0.02, X1 + 0.02]) {
        // the hoods goods come out of and go into
        add("box", [x, H + 0.31, Z], [HOOD, 0.03, W + 0.12], "#5A574F");
        for (const dz of [-W / 2 - 0.05, W / 2 + 0.05])
          add("box", [x, H + 0.15, Z + dz], [HOOD, 0.32, 0.02], "#5A574F");
        const out = x < 0 ? HOOD / 2 : -HOOD / 2;
        for (let k = 0; k < 5; k++)
          add(
            "box",
            [x + out, H + 0.21, Z - 0.13 + k * 0.065],
            [0.008, 0.17, 0.06],
            "#1F1E1D",
            undefined,
            [0.8, 0],
          );
        add("box", [x - out, H + 0.15, Z], [0.02, 0.32, W + 0.1], "#4C4944");
      }
      add("rbox", [X1 + 0.1, 0.36, Z + W / 2 + 0.17], [0.2, 0.2, 0.16], "#5A574F"); // gearbox
      add("fin", [X1 - 0.15, 0.36, Z + W / 2 + 0.17], [0.15, 0.26, 0.15], "#74726C", [0, 0, Q]); // its motor
    });
    const mat = rigged(machineMaterial(true), rig);
    const depth = lite ? null : rigged(new THREE.MeshDepthMaterial(), rig);
    return [...by].map(([g, items]) => rigMesh(GEO[g], items, mat, depth));
  });
  useEffect(() => () => built.forEach(disposeMesh), [built]);

  const belt = useKeyed(`${rig.size}|${n}|${machines.length}`, () => {
    const g = new THREE.PlaneGeometry(1, 1).rotateX(-Q);
    const slot = new THREE.InstancedBufferAttribute(new Float32Array(n), 1);
    const m = new THREE.InstancedMesh(g, beltMaterial(rig), n);
    factories.forEach((_, fi) => {
      const c = shedCenter(fi, n);
      m.setMatrixAt(fi, partMatrix(c, { p: [(X0 + X1) / 2, H + 0.026, Z], s: [LEN, 1, W] }));
      slot.setX(fi, at.line(fi));
    });
    g.setAttribute("aSlot", slot);
    m.receiveShadow = true;
    m.frustumCulled = false;
    return m;
  });
  useEffect(() => () => disposeMesh(belt), [belt]);

  const goods = useRef<Record<"sack" | "crate", THREE.InstancedMesh | null>>({ sack: null, crate: null });
  const goodsMat = useMemo(
    () => ({
      sack: new THREE.MeshStandardMaterial({ roughness: 0.88, metalness: 0 }),
      crate: plankMaterial(),
    }),
    [],
  );
  useEffect(
    () => () => {
      goodsMat.sack.dispose();
      goodsMat.crate.dispose();
    },
    [goodsMat],
  );
  const tmp = useMemo(() => new THREE.Matrix4(), []);
  const q = useMemo(() => new THREE.Quaternion(), []);
  const v = useMemo(() => new THREE.Vector3(), []);
  const sc = useMemo(() => new THREE.Vector3(), []);
  const kindOf = useMemo(() => kinds.split(",") as ("sack" | "crate")[], [kinds]);

  useFrame((_, raw) => {
    const dt = Math.min(raw, MAX_DT);
    const coast = 1 - Math.exp(-dt * 1.2);
    const count = { sack: 0, crate: 0 };
    for (let fi = 0; fi < n; fi++) {
      const k = at.line(fi) * 4;
      const R = rig.run;
      let on = 0;
      for (const m of machines) if (m.factory === factories[fi].id && isRunning(m)) on = 1;
      R[k + 2] += (on - R[k + 2]) * coast;
      const s = reduced ? 0 : R[k + 2] * SPEED;
      rig.turn(at.line(fi), dt, -s / ROLLER, 0, s / LEN); // rollers turn with the belt over them
      const mesh = goods.current[kindOf[fi]];
      if (!mesh) continue;
      const cx = shedCenter(fi, n).x;
      const sack = kindOf[fi] === "sack";
      for (let j = 0; j < ITEMS; j++) {
        const x = X0 + ((R[k + 3] + j / ITEMS) % 1) * LEN;
        // every item sits a little differently, and keeps its own angle all the way along
        q.setFromAxisAngle(v.set(0, 1, 0), Math.sin(j * 2.3 + fi) * 0.12);
        if (sack) sc.set(0.29, 0.13, 0.21);
        else sc.set(0.21, 0.17 + 0.03 * (j % 2), 0.22);
        mesh.setMatrixAt(count[kindOf[fi]]++, tmp.compose(v.set(cx + x, H + 0.03 + sc.y / 2, Z), q, sc));
      }
    }
    for (const g of ["sack", "crate"] as const) {
      const mesh = goods.current[g];
      if (!mesh) continue;
      mesh.count = count[g];
      mesh.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <group>
      {built.map((m) => (
        <primitive key={m.uuid} object={m} dispose={null} />
      ))}
      <primitive object={belt} dispose={null} />
      {(["sack", "crate"] as const).map((g) => (
        <instancedMesh
          key={g}
          ref={(m) => {
            goods.current[g] = m;
            for (let i = 0; m && i < n * ITEMS; i++)
              m.setColorAt(i, new THREE.Color(g === "sack" ? "#D9CDB2" : "#7B6347"));
          }}
          args={[GEO[g], goodsMat[g], Math.max(1, n * ITEMS)]}
          dispose={null}
          castShadow={!lite}
          receiveShadow
          frustumCulled={false}
        />
      ))}
    </group>
  );
}
