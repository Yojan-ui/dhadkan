// Shared geometry and materials for the machines, on the floor (instanced) and close up (one mesh each).
// Every geometry is a unit piece (1 x 1 x 1, axis along y, centred) that SHAPES scales and turns into place:
// a finned motor frame, a rounded casting, a lathe-turned drum (pump volute, stone casing), hex bolts, domed
// end shields, quarter-bend pipe elbows and V-groove pulleys. The materials are physically based: each part's
// paint carries its own roughness and metalness (enamel, cast iron, machined steel, rubber), a faint
// world-space grime and floor-contact darkening, and an emissive term the floor uses for a hot bearing.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Geo, Paint } from "./layout";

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
  for (let i = 0; i <= 6; i++) {
    const a = -Math.PI / 2 + (i / 6) * (Math.PI / 2);
    pts.push(new THREE.Vector2(0.5 - r + Math.cos(a) * r, -0.5 + r + Math.sin(a) * r));
  }
  for (let i = 0; i <= 6; i++) {
    const a = (i / 6) * (Math.PI / 2);
    pts.push(new THREE.Vector2(0.5 - r + Math.cos(a) * r, 0.5 - r + Math.sin(a) * r));
  }
  pts.push(new THREE.Vector2(0, 0.5));
  return new THREE.LatheGeometry(pts, 40);
}

/** A V-groove pulley (sheave): two flanges with a groove between, axis y, diameter 1, width 1. */
function sheave(): THREE.BufferGeometry {
  const p = [
    [0.12, -0.5],
    [0.5, -0.5],
    [0.5, -0.36],
    [0.36, -0.08],
    [0.36, 0.08],
    [0.5, 0.36],
    [0.5, 0.5],
    [0.12, 0.5],
    [0.12, -0.5],
  ].map(([x, y]) => new THREE.Vector2(x, y));
  const g = new THREE.LatheGeometry(p, seg(36));
  const hub = new THREE.CylinderGeometry(0.16, 0.16, 1.25, 16);
  return mergeGeometries([g.toNonIndexed(), hub.toNonIndexed()], false);
}

/** A quarter pipe bend, centre of the bend at the origin, ends along +x and +y; unit pipe diameter 1. */
function elbow(): THREE.BufferGeometry {
  const g = new THREE.TorusGeometry(0.75, 0.5, seg(14), seg(16), Math.PI / 2);
  g.translate(-0.375, -0.375, 0);
  return g;
}

// touch screens (phones, tablets) get rounder parts with fewer facets: about half the triangles, the same shapes
const LIGHT = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches;
const seg = (n: number) => (LIGHT ? Math.max(8, Math.round(n / 2)) : n);

export const GEO: Record<Geo, THREE.BufferGeometry> = {
  box: new THREE.BoxGeometry(1, 1, 1),
  rbox: new RoundedBoxGeometry(1, 1, 1, LIGHT ? 2 : 3, 0.07),
  cyl: new THREE.CylinderGeometry(0.5, 0.5, 1, seg(40)),
  cone: new THREE.CylinderGeometry(0.5, 0.18, 1, seg(36)),
  fin: finned(),
  drum: drum(),
  hex: new THREE.CylinderGeometry(0.5, 0.5, 1, 6),
  dome: new THREE.SphereGeometry(0.5, 28, 12, 0, Math.PI * 2, 0, Math.PI / 2).translate(0, -0.25, 0),
  elbow: elbow(),
  sheave: sheave(),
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
};

export const PAINTS: Record<Exclude<Paint, "accent">, string> = {
  body: "#74726C", // warm grey enamel (motor frames)
  iron: "#3E3C39",
  steel: "#C9CCD0",
  cream: "#E6DCC6",
  dark: "#1F1E1D",
  rubber: "#171615",
  brass: "#B88A4A",
};

/**
 * A MeshStandardMaterial that takes roughness, metalness and a hot-glow amount per instance (attribute
 * `aSurf` = rough, metal, heat) and adds a faint world-space grime plus darkening where a part meets the
 * floor. `instanced` = the attribute exists (the close-up passes plain uniforms instead).
 */
export function machineMaterial(instanced: boolean, opts: THREE.MeshStandardMaterialParameters = {}) {
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.5, metalness: 0.3, ...opts });
  mat.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec3 vWPos; varying vec3 vSurf;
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
         vSurf = ${instanced ? "aSurf" : "vec3(-1.0)"};`,
      );
    sh.fragmentShader = sh.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
         varying vec3 vWPos; varying vec3 vSurf;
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
         diffuseColor.rgb *= mix(0.55, 1.0, smoothstep(0.1, 0.42, vWPos.y));  // oil and shade at the foot`,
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
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
         if (vSurf.z > 0.0) totalEmissiveRadiance += vec3(1.0, 0.28, 0.04) * vSurf.z * (0.8 + 0.2 * grime);`,
      );
  };
  mat.customProgramCacheKey = () => (instanced ? "dk-machine-i" : "dk-machine");
  return mat;
}
