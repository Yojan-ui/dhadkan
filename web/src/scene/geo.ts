// Shared geometry and materials for the machines, on the floor (instanced) and close up (one mesh each).
// Every geometry is a unit piece (1 x 1 x 1, axis along y, centred) that SHAPES scales and turns into place:
// a finned motor frame, a rounded casting, a lathe-turned drum (pump volute, stone casing), hex bolts, domed
// end shields, quarter-bend pipe elbows and V-groove pulleys. The materials are physically based: each part's
// paint carries its own roughness and metalness (enamel, cast iron, machined steel, rubber), a faint
// world-space grime and floor-contact darkening, and an emissive term the floor uses for a hot bearing.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { SLOTS } from "./slots";
import type { Geo, Paint } from "./layout";

// three.js softens shadow edges by turning its five samples by a random angle at every screen pixel. That grain
// stays put on the screen while things move under it, so anything moving in a soft shadow sparkles. One fixed
// angle for all pixels gives the same softness and a still picture.
THREE.ShaderChunk.shadowmap_pars_fragment = THREE.ShaderChunk.shadowmap_pars_fragment.replace(
  "interleavedGradientNoise( gl_FragCoord.xy ) * PI2",
  "0.6",
);

/** A TEFC motor frame: a cylinder with cooling fins along its length. */
function finned(fins = 28, inner = 0.44, outer = 0.5): THREE.BufferGeometry {
  const s = new THREE.Shape();
  const steps = fins * 4;
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * Math.PI * 2;
    const k = i % 4; // fin: up, top, down, root
    const r = k === 1 || k === 2 ? outer : inner;
    const x = Math.cos(a) * r,
      y = Math.sin(a) * r;
    if (i === 0) s.moveTo(x, y);
    else s.lineTo(x, y);
  }
  const g = new THREE.ExtrudeGeometry(s, { depth: 1, bevelEnabled: false, curveSegments: 1, steps: 1 });
  g.translate(0, 0, -0.5);
  g.rotateX(Math.PI / 2); // extrude axis z -> y
  g.computeVertexNormals();
  return g;
}

/** A lathe-turned drum with rounded edges (pump volute, stone casing, bearing housing). */
function drum(): THREE.BufferGeometry {
  const pts: THREE.Vector2[] = [new THREE.Vector2(0, -0.5)];
  const r = 0.12;
  for (let i = 0; i <= 4; i++) {
    const a = -Math.PI / 2 + (i / 4) * (Math.PI / 2);
    pts.push(new THREE.Vector2(0.5 - r + Math.cos(a) * r, -0.5 + r + Math.sin(a) * r));
  }
  for (let i = 0; i <= 4; i++) {
    const a = (i / 4) * (Math.PI / 2);
    pts.push(new THREE.Vector2(0.5 - r + Math.cos(a) * r, 0.5 - r + Math.sin(a) * r));
  }
  pts.push(new THREE.Vector2(0, 0.5));
  return new THREE.LatheGeometry(pts, seg(32));
}

type P2 = [number, number];

/**
 * A turned part: the profile (radius, height) spun about y. Neighbouring faces share a smooth normal only when
 * they meet at a shallow angle, so a chamfer stays crisp and a fillet stays round.
 */
function turned(profile: P2[], n: number): THREE.BufferGeometry {
  const norms = profile.slice(1).map(([x1, y1], i) => {
    const [x0, y0] = profile[i];
    const l = Math.hypot(x1 - x0, y1 - y0) || 1;
    return [(y1 - y0) / l, -(x1 - x0) / l] as P2;
  });
  const at = (seg: number, end: 0 | 1): P2 => {
    const a = norms[seg],
      b = norms[seg + (end ? 1 : -1)];
    if (!b || a[0] * b[0] + a[1] * b[1] < 0.8) return a;
    const x = a[0] + b[0],
      y = a[1] + b[1],
      l = Math.hypot(x, y);
    return [x / l, y / l];
  };
  const pos: number[] = [],
    nor: number[] = [],
    idx: number[] = [];
  norms.forEach((_, s) => {
    const base = pos.length / 3;
    for (let i = 0; i <= n; i++) {
      const c = Math.cos((i / n) * Math.PI * 2),
        d = Math.sin((i / n) * Math.PI * 2);
      for (const e of [0, 1] as const) {
        const [r, y] = profile[s + e];
        const [nx, ny] = at(s, e);
        pos.push(r * c, y, r * d);
        nor.push(nx * c, ny, nx * d);
      }
    }
    for (let i = 0; i < n; i++) {
      const k = base + i * 2;
      idx.push(k, k + 1, k + 2, k + 1, k + 3, k + 2);
    }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
  g.setIndex(idx);
  return g;
}

/** Pieces merged into one geometry (position and normal only, so any two can be joined). */
function join(...gs: THREE.BufferGeometry[]): THREE.BufferGeometry {
  return mergeGeometries(
    gs.map((g) => {
      const f = g.index ? g.toNonIndexed() : g;
      for (const k of Object.keys(f.attributes)) if (k !== "position" && k !== "normal") f.deleteAttribute(k);
      return f;
    }),
    false,
  );
}
/** n copies of a piece around the y axis. */
const around = (n: number, make: (k: number) => THREE.BufferGeometry) =>
  Array.from({ length: n }, (_, k) => make(k).rotateY((k / n) * Math.PI * 2));

/** A V-groove pulley (sheave): a grooved rim on five spokes and a hub, so its turning can be seen. */
function sheave(): THREE.BufferGeometry {
  const rim = turned(
    [
      [0.31, -0.5],
      [0.5, -0.5],
      [0.5, -0.34],
      [0.38, -0.08],
      [0.38, 0.08],
      [0.5, 0.34],
      [0.5, 0.5],
      [0.31, 0.5],
      [0.31, -0.5],
    ],
    seg(40),
  );
  const hub = new THREE.CylinderGeometry(0.13, 0.13, 1.25, seg(18));
  const spokes = around(5, () => new THREE.BoxGeometry(0.24, 0.5, 0.075).translate(0.22, 0, 0));
  return join(rim, hub, ...spokes);
}

/** A fan blade: a thin slab from radius r0 to r1 whose pitch eases off towards the tip, like a cast fan's. */
function blade(r0: number, r1: number, chord: number, p0: number, p1: number): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(1, 1, 1, 5, 1, 1);
  const v = g.attributes.position;
  for (let i = 0; i < v.count; i++) {
    const t = v.getX(i) + 0.5; // 0 at the root, 1 at the tip
    const pitch = p0 + (p1 - p0) * t;
    const w = chord * (0.62 + 0.55 * t - 0.25 * t * t) * v.getZ(i) * 2 * 0.5;
    const h = v.getY(i) * 0.09;
    v.setXYZ(i, r0 + (r1 - r0) * t, h * Math.cos(pitch) + w * Math.sin(pitch) * 1.6, w * Math.cos(pitch));
  }
  g.computeVertexNormals();
  return g;
}

/** A motor's cooling fan: hub and seven pitched blades. */
function fan(): THREE.BufferGeometry {
  return join(
    new THREE.CylinderGeometry(0.15, 0.17, 1.3, seg(20)),
    ...around(7, () => blade(0.13, 0.49, 0.34, 0.7, 0.42)),
  );
}

/** A curved vane standing on a disc: from radius r0 to r1 while sweeping back by `sweep` radians. */
function vane(r0: number, r1: number, sweep: number, y0: number, y1: number, thick: number) {
  const n = 7;
  const g = new THREE.BoxGeometry(1, 1, 1, n, 1, 1);
  const v = g.attributes.position;
  for (let i = 0; i < v.count; i++) {
    const t = v.getX(i) + 0.5;
    const r = r0 + (r1 - r0) * t;
    const a = -sweep * t + (v.getZ(i) * thick) / r;
    v.setXYZ(i, Math.cos(a) * r, y0 + (y1 - y0) * (v.getY(i) + 0.5), Math.sin(a) * r);
  }
  g.computeVertexNormals();
  return g;
}

/** A pump impeller seen through the open casing: back shroud, hub nut, seven backward-curved vanes. */
function impeller(): THREE.BufferGeometry {
  return join(
    turned(
      [
        [0, -0.5],
        [0.5, -0.5],
        [0.5, -0.3],
        [0.2, -0.22],
        [0.15, 0.35],
        [0.09, 0.5],
        [0, 0.5],
      ],
      seg(40),
    ),
    ...around(7, () => vane(0.14, 0.49, 1.05, -0.32, 0.34, 0.032)),
  );
}

/** A blower's squirrel-cage wheel: two rims, a spider and many short forward-curved blades. */
function cage(): THREE.BufferGeometry {
  const ring = (y: number) =>
    turned(
      [
        [0.4, y - 0.05],
        [0.5, y - 0.05],
        [0.5, y + 0.05],
        [0.4, y + 0.05],
        [0.4, y - 0.05],
      ],
      seg(40),
    );
  return join(
    ring(-0.45),
    ring(0.45),
    new THREE.CylinderGeometry(0.1, 0.1, 1.1, seg(16)),
    ...around(5, () => new THREE.BoxGeometry(0.36, 0.12, 0.06).translate(0.24, 0.3, 0)),
    ...around(LIGHT ? 14 : 24, () => vane(0.4, 0.49, -0.16, -0.42, 0.42, 0.014)),
  );
}

/** A spiral casing (pump volute, blower housing) with a round open front, so the wheel inside can be seen. */
function casing(): THREE.BufferGeometry {
  const n = seg(56);
  const outline = (grow: number) => {
    const s = new THREE.Shape();
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const r = 0.43 + 0.062 * t + grow; // the scroll widens towards the outlet at the top
      const a = Math.PI / 2 + 0.35 + t * (Math.PI * 2 - 0.35);
      const x = Math.cos(a) * r,
        y = Math.sin(a) * r;
      if (i === 0) s.moveTo(x, y);
      else s.lineTo(x, y);
    }
    s.closePath();
    return s;
  };
  const ringed = (grow: number, hole: number) => {
    const s = outline(grow);
    s.holes.push(new THREE.Path().absarc(0, 0, hole, 0, Math.PI * 2, true));
    return s;
  };
  const cut = { curveSegments: seg(36), steps: 1 };
  const wall = new THREE.ExtrudeGeometry(ringed(-0.02, 0.35), {
    ...cut,
    depth: 0.74,
    bevelEnabled: true,
    bevelSize: 0.02,
    bevelThickness: 0.05,
    bevelSegments: 2,
  }).translate(0, 0, -0.29);
  const back = new THREE.ExtrudeGeometry(outline(0), { ...cut, depth: 0.16, bevelEnabled: false }).translate(
    0,
    0,
    -0.5,
  );
  const rim = turned(
    [
      [0.335, 0.4],
      [0.41, 0.4],
      [0.41, 0.56],
      [0.335, 0.56],
      [0.335, 0.4],
    ],
    seg(44),
  ); // the bolted front ring
  // extrusions run along z; every unit piece's axis is y
  return join(wall.rotateX(-Math.PI / 2), back.rotateX(-Math.PI / 2), rim);
}

/** A spur gear with lightening holes read as spokes. Two of these with matching teeth mesh. */
function gear(teeth: number): THREE.BufferGeometry {
  const s = new THREE.Shape();
  const step = (Math.PI * 2) / teeth;
  const ro = 0.5 + 1 / teeth / 1.6,
    ri = 0.5 - 1.1 / teeth / 1.6;
  for (let i = 0; i < teeth; i++)
    [
      [-0.27, ri],
      [-0.13, ro],
      [0.13, ro],
      [0.27, ri],
    ].forEach(([f, r], k) => {
      const a = (i + f) * step;
      if (i === 0 && k === 0) s.moveTo(Math.cos(a) * r, Math.sin(a) * r);
      else s.lineTo(Math.cos(a) * r, Math.sin(a) * r);
    });
  s.closePath();
  for (let k = 0; k < 5; k++) {
    const a = (k / 5) * Math.PI * 2;
    s.holes.push(
      new THREE.Path().absarc(Math.cos(a) * 0.26, Math.sin(a) * 0.26, 0.085, 0, Math.PI * 2, true),
    );
  }
  const g = new THREE.ExtrudeGeometry(s, { depth: 1, bevelEnabled: false, curveSegments: 5 });
  g.translate(0, 0, -0.5).rotateX(-Math.PI / 2);
  return join(g, new THREE.CylinderGeometry(0.12, 0.12, 1.5, seg(16)));
}

/** A flanged shaft coupling: two flanges, a rubber gap and six bolts that show it turning. */
function coupling(): THREE.BufferGeometry {
  const half = (y: number) => new THREE.CylinderGeometry(0.5, 0.5, 0.34, seg(28)).translate(0, y, 0);
  return join(
    half(-0.3),
    half(0.3),
    new THREE.CylinderGeometry(0.42, 0.42, 0.3, seg(20)),
    new THREE.CylinderGeometry(0.24, 0.24, 1.7, seg(16)),
    ...around(6, () => new THREE.CylinderGeometry(0.06, 0.06, 1.24, 6).translate(0.36, 0, 0)),
  );
}

/** A fan guard: three wire rings and eight bars. */
function guard(): THREE.BufferGeometry {
  return join(
    ...[0.2, 0.35, 0.48].map((r) =>
      new THREE.TorusGeometry(r, 0.016, 4, seg(24)).rotateX(Math.PI / 2).scale(1, 3, 1),
    ),
    ...around(8, () => new THREE.BoxGeometry(0.42, 0.09, 0.022).translate(0.28, 0, 0)),
  );
}

/** A valve handwheel. */
function handwheel(): THREE.BufferGeometry {
  return join(
    new THREE.TorusGeometry(0.44, 0.06, 7, seg(28)).rotateX(Math.PI / 2),
    new THREE.CylinderGeometry(0.1, 0.1, 0.5, 10),
    ...around(4, () => new THREE.BoxGeometry(0.4, 0.07, 0.07).translate(0.22, 0, 0)),
  );
}

/** A dressed millstone: a thick disc with a rim band and raised lands between its furrows. */
function millstone(): THREE.BufferGeometry {
  return join(
    turned(
      [
        [0, -0.5],
        [0.5, -0.5],
        [0.5, 0.32],
        [0.47, 0.36],
        [0.12, 0.36],
        [0.12, 0.2],
        [0, 0.2],
      ],
      seg(44),
    ),
    ...around(10, () => vane(0.15, 0.45, 0.5, 0.3, 0.5, 0.05)),
  );
}

/** Warp yarns: parallel threads a pitch apart, half of the sheet (the other half is a second copy, one pitch over). */
function yarns(): THREE.BufferGeometry {
  return join(
    ...Array.from({ length: YARNS }, (_, k) =>
      new THREE.BoxGeometry(0.42 / (YARNS * 2), 1, 1).translate((k + 0.25) / YARNS - 0.5, 0, 0),
    ),
  );
}

/** A heddle frame: a light frame with the healds that lift the yarns. */
function heddle(): THREE.BufferGeometry {
  return join(
    new THREE.BoxGeometry(1, 0.13, 1).translate(0, 0.435, 0),
    new THREE.BoxGeometry(1, 0.13, 1).translate(0, -0.435, 0),
    new THREE.BoxGeometry(0.03, 1, 1).translate(-0.485, 0, 0),
    new THREE.BoxGeometry(0.03, 1, 1).translate(0.485, 0, 0),
    ...Array.from({ length: YARNS }, (_, k) =>
      new THREE.BoxGeometry(0.005, 0.8, 0.3).translate((k + 0.25) / YARNS - 0.5, 0, 0),
    ),
  );
}

/** A rolled steel section (I-beam) standing along y. */
function ibeam(): THREE.BufferGeometry {
  return join(
    new THREE.BoxGeometry(1, 1, 0.16).translate(0, 0, 0.42),
    new THREE.BoxGeometry(1, 1, 0.16).translate(0, 0, -0.42),
    new THREE.BoxGeometry(0.16, 1, 0.7),
  );
}

/** Profiled wall sheet: ribs along its length (x), so a wall reads as sheet metal and not as a slab. */
function sheet(): THREE.BufferGeometry {
  const ribs = 22;
  const s = new THREE.Shape();
  s.moveTo(-0.5, -0.5);
  for (let k = 0; k < ribs; k++)
    for (const [f, z] of [
      [0.08, 0.1],
      [0.2, 0.5],
      [0.52, 0.5],
      [0.64, 0.1],
    ])
      s.lineTo((k + f) / ribs - 0.5, z);
  s.lineTo(0.5, 0.1);
  s.lineTo(0.5, -0.5);
  s.closePath();
  return join(
    new THREE.ExtrudeGeometry(s, { depth: 1, bevelEnabled: false })
      .translate(0, 0, -0.5)
      .rotateX(-Math.PI / 2),
  );
}

/** A filled sack: a rounded box pinched at its ends. */
function sack(): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(1, 1, 1, 6, 4, 4);
  const v = g.attributes.position;
  for (let i = 0; i < v.count; i++) {
    const x = v.getX(i) * 2,
      y = v.getY(i) * 2,
      z = v.getZ(i) * 2;
    const k = 1 - 0.35 * Math.pow(Math.abs(x), 3); // thinner towards the stitched ends
    v.setXYZ(
      i,
      (x * (1 - 0.06 * (y * y + z * z))) / 2,
      (y * k * (1 - 0.18 * z * z)) / 2,
      (z * (1 - 0.1 * x * x) * (1 - 0.12 * y * y)) / 2,
    );
  }
  g.computeVertexNormals();
  return g;
}

/** A wooden crate: a box with corner posts. Its planks are painted on by the material (see plankMaterial): real
 * gaps have ledges thinner than a pixel, which sparkle as the crate rides past. */
function crate(): THREE.BufferGeometry {
  const parts: THREE.BufferGeometry[] = [new THREE.BoxGeometry(0.95, 0.95, 0.95)];
  for (const x of [-0.44, 0.44])
    for (const z of [-0.44, 0.44]) parts.push(new THREE.BoxGeometry(0.12, 1, 0.12).translate(x, 0, z));
  return join(...parts);
}

/** A quarter pipe bend, centre of the bend at the origin, ends along +x and +y; unit pipe diameter 1. */
function elbow(): THREE.BufferGeometry {
  const g = new THREE.TorusGeometry(0.75, 0.5, seg(14), seg(16), Math.PI / 2);
  g.translate(-0.375, -0.375, 0);
  return g;
}

// touch screens (phones, tablets) get rounder parts with fewer facets: about half the triangles, the same shapes
const LIGHT = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches;
/** threads in one half of a loom's warp */
export const YARNS = 14;
const seg = (n: number) => (LIGHT ? Math.max(8, Math.round(n / 2)) : n);

export const GEO: Record<Geo, THREE.BufferGeometry> = {
  box: new THREE.BoxGeometry(1, 1, 1),
  rbox: new RoundedBoxGeometry(1, 1, 1, LIGHT ? 1 : 2, 0.07),
  cyl: new THREE.CylinderGeometry(0.5, 0.5, 1, seg(32)),
  cone: new THREE.CylinderGeometry(0.5, 0.18, 1, seg(36)),
  fin: finned(),
  drum: drum(),
  hex: new THREE.CylinderGeometry(0.5, 0.5, 1, 6),
  dome: new THREE.SphereGeometry(0.5, 28, 12, 0, Math.PI * 2, 0, Math.PI / 2).translate(0, -0.25, 0),
  elbow: elbow(),
  sheave: sheave(),
  fan: fan(),
  impeller: impeller(),
  cage: cage(),
  casing: casing(),
  gear22: gear(22),
  gear20: gear(20),
  coupling: coupling(),
  guard: guard(),
  hand: handwheel(),
  stone: millstone(),
  yarns: yarns(),
  heddle: heddle(),
  ibeam: ibeam(),
  sheet: sheet(),
  sack: sack(),
  crate: crate(),
};
GEO.dome.scale(1, 2, 1); // a hemisphere whose height is 1 like every other unit piece

/** Roughness, metalness of each paint (an enamelled casting, bare cast iron, machined steel...). */
export const SURFACE: Record<Paint, [number, number]> = {
  body: [0.38, 0.12], // enamel paint
  accent: [0.34, 0.15], // enamel, the machine's colour
  iron: [0.62, 0.55], // cast iron, painted over long ago
  steel: [0.2, 1.0], // machined shaft, polished pulley face
  cream: [0.75, 0.0], // cotton, flour sacks
  dark: [0.48, 0.45], // black end shields, bearing housings
  rubber: [0.82, 0.0], // belts, hoses, cable
  brass: [0.3, 1.0], // gauge bezels, valve wheels
  grain: [0.9, 0.0], // wheat in the hopper
  stone: [0.85, 0.0], // the millstone
  paint: [0.5, 0.1], // safety yellow, muted
};
/** A turning or sliding part is duller than the same metal at rest: polished teeth and rims flash as they pass the light. */
export const surfaceOf = (paint: Paint, moves: boolean): [number, number] => {
  const [rough, metal] = SURFACE[paint];
  return moves ? [Math.max(rough, 0.55), Math.min(metal, 0.6)] : [rough, metal];
};

export const PAINTS: Record<Exclude<Paint, "accent">, string> = {
  body: "#74726C", // warm grey enamel (motor frames)
  iron: "#3E3C39",
  steel: "#C9CCD0",
  cream: "#E6DCC6",
  dark: "#1F1E1D",
  rubber: "#171615",
  brass: "#B88A4A",
  grain: "#A97F43",
  stone: "#8C867A",
  paint: "#8A7A3A",
};

/**
 * A MeshStandardMaterial that takes roughness, metalness and a hot-glow amount per instance (attribute
 * `aSurf` = rough, metal, how much of its machine's heat it shows) and adds a faint world-space grime plus darkening where a part meets the
 * floor. `instanced` = the attribute exists (the close-up passes plain uniforms instead).
 */
export function machineMaterial(instanced: boolean, opts: THREE.MeshStandardMaterialParameters = {}) {
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.5, metalness: 0.3, ...opts });
  mat.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec3 vWPos; varying vec3 vSurf; varying float vLift;
         ${instanced ? "attribute vec3 aSurf;" : ""}`,
      )
      .replace(
        "#include <worldpos_vertex>",
        `#include <worldpos_vertex>
         vec4 wp4 = vec4(transformed, 1.0);
         #ifdef USE_INSTANCING
           wp4 = instanceMatrix * wp4;
         #endif
         vWPos = (modelMatrix * wp4).xyz;
         vSurf = ${instanced ? "aSurf" : "vec3(-1.0)"};
         vLift = 0.0;
         #ifdef DK_RIG
           vWPos = dkRest;
           vSurf.z *= dkHeat;
           vLift = dkSig.w;
           // a glint that jumps about as a polished part turns or rattles reads as flicker: blur it while it moves
           float dkMoves = aMotion.x > 1.5 && aMotion.x < 3.5 ? 0.42 : min(0.42, dkSig.y * 12.0);
           vSurf.x = max(vSurf.x, dkMoves);
         #endif`,
      );
    sh.fragmentShader = sh.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec3 vWPos; varying vec3 vSurf; varying float vLift;
         float gHash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
         float gNoise(vec3 x) {
           vec3 i = floor(x); vec3 f = fract(x); f = f * f * (3.0 - 2.0 * f);
           return mix(mix(mix(gHash(i), gHash(i + vec3(1,0,0)), f.x), mix(gHash(i + vec3(0,1,0)), gHash(i + vec3(1,1,0)), f.x), f.y),
                      mix(mix(gHash(i + vec3(0,0,1)), gHash(i + vec3(1,0,1)), f.x), mix(gHash(i + vec3(0,1,1)), gHash(i + vec3(1,1,1)), f.x), f.y), f.z);
         }`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         float grime = gNoise(vWPos * 9.0) * 0.6 + gNoise(vWPos * 31.0) * 0.4;
         diffuseColor.rgb *= 0.86 + 0.18 * grime;
         diffuseColor.rgb *= mix(0.55, 1.0, smoothstep(0.1, 0.42, vWPos.y));  // oil and shade at the foot
         diffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0), 0.14 * vLift);      // the machine under the mouse`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
         if (vSurf.x >= 0.0) roughnessFactor = vSurf.x;
         roughnessFactor = clamp(roughnessFactor + (grime - 0.5) * 0.18, 0.04, 1.0);`,
      )
      .replace(
        "#include <metalnessmap_fragment>",
        `#include <metalnessmap_fragment>
         if (vSurf.y >= 0.0) metalnessFactor = vSurf.y;`,
      )
      .replace(
        "#include <aomap_fragment>",
        `#include <aomap_fragment>
         // a lamp's reflection on polished steel must stay under the bloom threshold: a glint that crosses it as
         // the part turns or the camera drifts flashes across the screen
         reflectedLight.directSpecular = min(reflectedLight.directSpecular, vec3(0.7));`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
         if (vSurf.z > 0.0) totalEmissiveRadiance += vec3(1.0, 0.28, 0.04) * vSurf.z * (0.8 + 0.2 * grime);`,
      );
  };
  mat.customProgramCacheKey = () => (instanced ? "dk-machine-i" : "dk-machine");
  return mat;
}

/** Rough wood with the gaps between its planks drawn in, softened to a pixel and gone before they get thinner. */
export function plankMaterial() {
  const m = new THREE.MeshStandardMaterial({ roughness: 0.88, metalness: 0 });
  m.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vBox;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvBox = position;");
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vBox;")
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
         float across = abs(vBox.y) > 0.474 ? vBox.x : vBox.y;        // planks run along the lid, and round the sides
         float board = across * 4.0;
         float bw = fwidth(board);
         float gap = 1.0 - smoothstep(0.045, 0.045 + bw, abs(fract(board) - 0.5));
         diffuseColor.rgb *= 1.0 - 0.6 * gap * (1.0 - smoothstep(0.2, 0.45, bw));
         diffuseColor.rgb *= 0.92 + 0.16 * fract(sin(floor(board + 0.5) * 12.9898) * 43758.5453);`,
      );
  };
  m.customProgramCacheKey = () => "dk-planks";
  return m;
}

/**
 * A shed's floor: sealed concrete with expansion joints and a hazard-bordered pad under each machine. All of it is worked out per pixel with soft edges that fade out before they get thinner than a
 * pixel, so nothing crawls or shimmers as the camera drifts.
 */
export function floorMaterial() {
  const mat = machineMaterial(false, { color: "#2B2A28", roughness: 0.46, metalness: 0 });
  const base = mat.onBeforeCompile;
  mat.onBeforeCompile = (sh, r) => {
    base.call(mat, sh, r);
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec2 vShed;")
      .replace(
        "#include <worldpos_vertex>",
        "#include <worldpos_vertex>\nvShed = (instanceMatrix * vec4(transformed, 1.0)).xz - instanceMatrix[3].xz;",
      );
    const pads = SLOTS.slice(0, 4)
      .map(([x, z]) => `pad = min(pad, sdPad(vShed - vec2(${x.toFixed(3)}, ${z.toFixed(3)})));`)
      .join("\n");
    sh.fragmentShader = sh.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec2 vShed;
         float ink(float d, float w) {                 // a painted line of half width w at distance d
           float f = max(fwidth(d), 1e-5);
           return (1.0 - smoothstep(w - f * 0.5, w + f * 0.5, abs(d))) * min(1.0, 2.0 * w / f);
         }
         float sdPad(vec2 p) { vec2 q = abs(p) - vec2(1.28, 0.74); return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0); }`,
      )
      .replace(
        "diffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0), 0.14 * vLift);",
        `float top = step(0.119, vWPos.y);
         vec2 bay = abs(fract(vShed / 1.4 + 0.5) - 0.5) * 1.4;
         float joint = max(ink(bay.x, 0.006), ink(bay.y, 0.006));
         float pad = 9.0;
         ${pads}
         float stripe = abs(fract((vShed.x + vShed.y) * 4.5) - 0.5) * 2.0;
         float sf = fwidth((vShed.x + vShed.y) * 4.5) * 2.0;
         float hatch = mix(smoothstep(0.5 - sf, 0.5 + sf, stripe), 0.5, smoothstep(0.35, 0.9, sf));
         float border = ink(pad, 0.028);
         float worn = 0.55 + 0.45 * gNoise(vWPos * 3.1);
         diffuseColor.rgb /= mix(0.55, 1.0, smoothstep(0.1, 0.42, vWPos.y));   // a floor has no foot to shade
         diffuseColor.rgb *= 0.78 + 0.3 * gNoise(vWPos * 1.3);
         diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.45, joint * top);
         diffuseColor.rgb = mix(diffuseColor.rgb, mix(vec3(0.03), vec3(0.25, 0.19, 0.055), hatch), border * top * worn * 0.85);`,
      );
  };
  mat.customProgramCacheKey = () => "dk-floor";
  return mat;
}
