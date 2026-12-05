// Equipment with no sensor, drawn where the SIMULATED layout (data/sim/plant.json) puts it: the incoming
// power line and transformer behind each shed, the distribution panels on the side wall, an air compressor
// with its receiver, a water tank, a test sump, the intake hopper and the dispatch bay. It is scenery: it
// never gets a status ring, and hovering it says "not monitored". Static instanced meshes, nothing per frame
// except the panels' faint glow.
import { useMemo } from "react";
import * as THREE from "three";
import type { Factory, Plant, PlantNode } from "../api";
import { SHED, shedCenter } from "./layout";
import { Static, UNIT_CONE, UNIT_CYL, type Piece } from "./static";

export interface UtilSpot {
  id: string;
  kind: string;
  label: string;
  at: THREE.Vector3; // world position of the top, for its tag
  size: [number, number, number];
  center: THREE.Vector3;
}

const COL = {
  iron: "#3E4247",
  steel: "#5B6067",
  oil: "#3B403B",
  panel: "#2C2F34",
  tank: "#46525A",
  water: "#18242B",
  cream: "#D7CCB2",
  roll: "#BDB4A2",
  pallet: "#5E4B35",
  wire: "#1E1F22",
  porcelain: "#8C8A84",
};

/** Pieces for one utility, in world coordinates; `h` is its height (for the tag). */
function utilityPieces(u: PlantNode, c: THREE.Vector3, goods: string) {
  const box: Piece[] = [];
  const cyl: Piece[] = [];
  const cone: Piece[] = [];
  const glow: Piece[] = [];
  const X = c.x + u.x,
    Z = c.z + u.z;
  const B = (
    x: number,
    y: number,
    z: number,
    s: [number, number, number],
    col: string,
    r?: [number, number, number],
  ) => box.push({ p: [X + x, y, Z + z], s, c: col, r });
  const Y = (
    x: number,
    y: number,
    z: number,
    s: [number, number, number],
    col: string,
    r?: [number, number, number],
  ) => cyl.push({ p: [X + x, y, Z + z], s, c: col, r });
  let h = 1,
    size: [number, number, number] = [1, 1, 1];
  switch (u.kind) {
    case "grid": {
      Y(0, 1.9, 0, [0.12, 3.8, 0.12], "#4A4640");
      B(0, 3.6, 0, [1.2, 0.08, 0.08], COL.steel);
      for (const dx of [-0.5, 0, 0.5]) Y(dx, 3.72, 0, [0.06, 0.16, 0.06], COL.porcelain);
      // three conductors down to the transformer's bushings
      for (const dx of [-0.25, 0, 0.25]) {
        const len = Math.hypot(0.75, 3.7 - 1.35);
        B(dx * 0.6, (3.7 + 1.35) / 2, 0.37, [0.012, 0.012, len], COL.wire, [
          Math.atan2(3.7 - 1.35, 0.75),
          0,
          0,
        ]);
      }
      h = 3.9;
      size = [1.3, 3.9, 0.5];
      break;
    }
    case "transformer": {
      B(0, 0.08, 0, [1.3, 0.16, 1.0], "#2F3236");
      B(0, 0.62, 0, [0.8, 0.9, 0.55], COL.oil);
      for (let k = 0; k < 5; k++)
        for (const sx of [-1, 1]) B(sx * 0.46, 0.62, -0.2 + k * 0.1, [0.1, 0.72, 0.03], COL.oil);
      for (const dx of [-0.22, 0, 0.22]) Y(dx, 1.22, 0.12, [0.07, 0.28, 0.07], COL.porcelain);
      for (const [fx, fz] of [
        [-0.75, -0.6],
        [0.75, -0.6],
        [-0.75, 0.6],
        [0.75, 0.6],
      ])
        B(fx, 0.6, fz, [0.04, 1.2, 0.04], "#3A3C40"); // fence posts
      for (const fz of [-0.6, 0.6]) B(0, 1.05, fz, [1.5, 0.03, 0.02], "#3A3C40");
      h = 1.4;
      size = [1.6, 1.4, 1.3];
      break;
    }
    case "db": {
      B(0, 0.95, 0, [0.22, 1.3, 0.62], COL.panel);
      B(0.115, 0.95, 0, [0.01, 1.22, 0.012], "#43474D");
      B(0.12, 1.42, -0.18, [0.02, 0.1, 0.14], "#1C1E21"); // meter window
      glow.push({ p: [X + 0.125, 1.42, Z + 0.16], s: [0.02, 0.04, 0.04], c: "#C9A46A" });
      h = 1.7;
      size = [0.4, 1.7, 0.8];
      break;
    }
    case "compressor": {
      B(0, 0.08, 0, [1.0, 0.1, 0.55], COL.iron);
      Y(-0.22, 0.32, 0, [0.3, 0.42, 0.3], "#55595F", [0, 0, Math.PI / 2]);
      B(0.18, 0.36, 0, [0.3, 0.4, 0.32], COL.steel);
      Y(0.18, 0.66, 0, [0.22, 0.2, 0.22], "#3A3E44");
      Y(0, 0.95, -0.55, [0.44, 1.5, 0.44], COL.tank); // the air receiver, standing
      Y(0, 1.72, -0.55, [0.3, 0.06, 0.3], COL.steel);
      Y(0.2, 1.2, -0.45, [0.08, 0.02, 0.08], COL.cream, [Math.PI / 2, 0, 0]); // gauge
      h = 1.9;
      size = [1.1, 1.9, 1.2];
      break;
    }
    case "tank": {
      for (const [dx, dz] of [
        [-0.3, -0.3],
        [0.3, -0.3],
        [-0.3, 0.3],
        [0.3, 0.3],
      ])
        B(dx * 0.8, 0.32, dz * 0.8, [0.05, 0.6, 0.05], COL.iron);
      B(0, 0.63, 0, [0.7, 0.05, 0.7], COL.iron);
      Y(0, 1.15, 0, [0.62, 1.0, 0.62], COL.tank);
      Y(0, 1.68, 0, [0.44, 0.06, 0.44], COL.steel);
      h = 1.8;
      size = [0.7, 1.8, 0.7];
      break;
    }
    case "sump": {
      for (const dz of [-0.48, 0.48]) B(0, 0.17, dz, [2.0, 0.1, 0.06], "#3A3D41");
      for (const dx of [-0.98, 0.98]) B(dx, 0.17, 0, [0.06, 0.1, 1.0], "#3A3D41");
      B(0, 0.125, 0, [1.9, 0.01, 0.9], COL.water);
      h = 0.4;
      size = [2.0, 0.4, 1.0];
      break;
    }
    case "hopper": {
      for (const [dx, dz] of [
        [-0.32, -0.32],
        [0.32, -0.32],
        [-0.32, 0.32],
        [0.32, 0.32],
      ])
        B(dx, 0.55, dz, [0.06, 1.0, 0.06], COL.iron);
      cone.push({ p: [X, 1.45, Z], s: [1.0, 0.9, 1.0], c: "#6A6E73" });
      Y(0, 1.86, 0, [0.9, 0.04, 0.9], "#C2B48E"); // grain
      Y(0, 0.85, 0, [0.14, 0.4, 0.14], COL.steel);
      h = 2.0;
      size = [1.1, 2.0, 1.1];
      break;
    }
    case "dispatch": {
      B(0, 0.18, 0, [1.1, 0.12, 0.9], COL.pallet);
      if (goods === "roll")
        for (let k = 0; k < 3; k++)
          Y(-0.32 + k * 0.32, 0.38, 0, [0.28, 0.85, 0.28], COL.roll, [Math.PI / 2, 0, 0]);
      else if (goods === "sack")
        for (let k = 0; k < 6; k++)
          B(-0.27 + (k % 3) * 0.27, 0.31 + Math.floor(k / 3) * 0.14, 0, [0.25, 0.13, 0.72], COL.cream);
      else
        for (let k = 0; k < 4; k++)
          B(-0.25 + (k % 2) * 0.5, 0.42 + Math.floor(k / 2) * 0.3, 0, [0.38, 0.28, 0.6], "#6F6A62");
      h = 0.9;
      size = [1.2, 0.9, 1.0];
      break;
    }
  }
  return { box, cyl, cone, glow, h, size };
}

export function useUtilities(factories: Factory[], plant: Plant | undefined) {
  return useMemo(() => {
    const out = {
      box: [] as Piece[],
      cyl: [] as Piece[],
      cone: [] as Piece[],
      glow: [] as Piece[],
      spots: [] as UtilSpot[],
    };
    if (!plant) return out;
    factories.forEach((f, i) => {
      const c = shedCenter(i, factories.length);
      const lay = plant.factories[f.id];
      if (!lay) return;
      for (const [id, u] of Object.entries(lay.utilities)) {
        const p = utilityPieces(u, c, lay.conveyor?.goods ?? "crate");
        out.box.push(...p.box);
        out.cyl.push(...p.cyl);
        out.cone.push(...p.cone);
        out.glow.push(...p.glow);
        out.spots.push({
          id,
          kind: u.kind ?? "",
          label: u.label ?? plant.kinds[u.kind ?? ""] ?? id,
          at: new THREE.Vector3(c.x + u.x, p.h + 0.15, c.z + u.z),
          center: new THREE.Vector3(c.x + u.x, p.h / 2, c.z + u.z),
          size: p.size,
        });
      }
    });
    return out;
  }, [factories, plant]);
}

/** Where a utility's links start and end (its top for power and air, its base for water). */
export function utilityPort(spot: UtilSpot, kind: string) {
  const y =
    kind === "water" ? 0.3 : kind === "power" ? Math.min(spot.size[1], SHED.roof - 0.8) : spot.size[1] * 0.7;
  return new THREE.Vector3(spot.center.x, y, spot.center.z);
}

export function Utilities({
  util,
  onHover,
}: {
  util: ReturnType<typeof useUtilities>;
  onHover: (id: string | null) => void;
}) {
  const mats = useMemo(
    () => ({
      metal: new THREE.MeshStandardMaterial({ roughness: 0.55, metalness: 0.4 }),
      glow: new THREE.MeshBasicMaterial({ toneMapped: false }),
    }),
    [],
  );
  const hits = util.spots;
  return (
    <group>
      <Static items={util.box} material={mats.metal} />
      <Static items={util.cyl} geo={UNIT_CYL} material={mats.metal} />
      <Static items={util.cone} geo={UNIT_CONE} material={mats.metal} />
      <Static items={util.glow} material={mats.glow} shadows={false} />
      <instancedMesh
        args={[undefined, undefined, Math.max(1, hits.length)]}
        onUpdate={(m) => {
          hits.forEach((h, i) =>
            m.setMatrixAt(
              i,
              new THREE.Matrix4().compose(h.center, new THREE.Quaternion(), new THREE.Vector3(...h.size)),
            ),
          );
          m.count = hits.length;
          m.instanceMatrix.needsUpdate = true;
          m.computeBoundingSphere();
        }}
        onPointerMove={(e) => {
          e.stopPropagation();
          if (e.instanceId != null) onHover(hits[e.instanceId].id);
        }}
        onPointerOut={() => onHover(null)}
      >
        <boxGeometry />
        <meshBasicMaterial visible={false} />
      </instancedMesh>
    </group>
  );
}
