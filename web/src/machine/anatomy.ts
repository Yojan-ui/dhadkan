// Which drawn piece belongs to which named part. The floor draws every machine from scene/layout.ts
// SHAPES (boxes, cylinders, spinners, belts); the close-up draws the same pieces one by one, so a part
// can be coloured by its health and hovered. The names are the server's (server/machine_twin.py PARTS).
// Index k of `parts` / `spin` names SHAPES[shape].parts[k] / .spin[k]; null = decoration, no part.
import type { Shape } from "../api";
import type { Part } from "../scene/layout";

const H = Math.PI / 2;

export interface Anatomy {
  parts: (string | null)[];
  spin: (string | null)[];
  belt: string | null;
  /** pieces the floor does not draw but the close-up needs (bearing caps on a bare motor) */
  extra: { id: string; part: Part }[];
}

export const ANATOMY: Record<Shape, Anatomy> = {
  pump: {
    parts: ["base", "base", "motor", "bearing_nde", "bearing_de", "motor", "motor", "volute", "base", "inlet",
            "inlet", "inlet", "volute", "volute", "volute", "volute"], // prettier-ignore
    spin: ["coupling", "motor", "impeller"],
    belt: null,
    extra: [],
  },
  motor: {
    parts: ["base", "base", "motor", "bearing_nde", "bearing_de", "motor", "pulleys", "base", "housing",
            "housing", "housing", "housing", "pulleys"], // prettier-ignore
    spin: ["pulleys", "pulleys", "wheel", "motor"],
    belt: "belt",
    extra: [],
  },
  loom: {
    parts: ["frame", "frame", "frame", "frame", "frame", "frame", "frame", "crank", "frame", "frame", "frame",
            "crank", "motor", "frame"], // prettier-ignore
    spin: ["motor", "flywheel", "crank", "motor"],
    belt: "belt",
    extra: [
      {
        id: "bearing_nde",
        part: { g: "cyl", p: [-1.2, 0.2, 0.36], s: [0.31, 0.04, 0.31], r: [0, 0, H], c: "dark" },
      },
      {
        id: "bearing_de",
        part: { g: "cyl", p: [-0.8, 0.2, 0.36], s: [0.31, 0.04, 0.31], r: [0, 0, H], c: "dark" },
      },
    ],
  },
  mill: {
    parts: ["stand", "stone", "stone", "stone", "stone", "stand", null, "motor", "stand"],
    spin: ["pulleys", "pulleys", "motor", "stone"],
    belt: "belt",
    extra: [
      {
        id: "bearing_nde",
        part: { g: "cyl", p: [1.04, 0.2, -0.05], s: [0.33, 0.04, 0.33], r: [0, 0, H], c: "dark" },
      },
      {
        id: "bearing_de",
        part: { g: "cyl", p: [0.6, 0.2, -0.05], s: [0.33, 0.04, 0.33], r: [0, 0, H], c: "dark" },
      },
    ],
  },
};
