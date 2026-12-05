// The plant graph on the client: what stops downstream when a machine stops (material edges only, the same
// rule as server/plant.py), which links touch a node, and who shares a feed. Pure functions (no three.js),
// so they run under node:test. The layout is SIMULATED (data/sim/plant.json); rupee estimates come from the
// backend only.
import type { EdgeKind, Plant, PlantEdge } from "../api";

export interface Reach {
  id: string;
  depth: number;
}

/** Edges of the factory that holds `id` (machine or utility), or [] if it is not in the layout. */
export function factoryEdges(plant: Plant | undefined, id: string): PlantEdge[] {
  if (!plant) return [];
  for (const f of Object.values(plant.factories)) if (id in f.machines || id in f.utilities) return f.edges;
  return [];
}

/** Breadth first along material edges: everything that runs out of work when `id` stops, with its depth. */
export function downstream(edges: PlantEdge[], id: string): Reach[] {
  const next = new Map<string, string[]>();
  for (const e of edges) if (e.kind === "material") next.set(e.from, [...(next.get(e.from) ?? []), e.to]);
  const seen = new Set([id]);
  const out: Reach[] = [];
  const q: Reach[] = [{ id, depth: 0 }];
  while (q.length) {
    const n = q.shift() as Reach;
    for (const b of next.get(n.id) ?? [])
      if (!seen.has(b)) {
        seen.add(b);
        out.push({ id: b, depth: n.depth + 1 });
        q.push({ id: b, depth: n.depth + 1 });
      }
  }
  return out;
}

/** Edges on the cascade path from `id` (material edges between nodes that stop), for the ripple. */
export function cascadeEdges(edges: PlantEdge[], id: string): PlantEdge[] {
  const hit = new Set([id, ...downstream(edges, id).map((r) => r.id)]);
  return edges.filter((e) => e.kind === "material" && hit.has(e.from) && hit.has(e.to));
}

/** Edges that touch `id` (to highlight a selected machine's links). */
export function touching(edges: PlantEdge[], id: string): PlantEdge[] {
  return edges.filter((e) => e.from === id || e.to === id);
}

/** Machines fed from the same source as `id`, by kind (power panel, compressor, water). */
export function sharedFeeds(
  edges: PlantEdge[],
  machines: Set<string>,
  id: string,
): Partial<Record<EdgeKind, string[]>> {
  const out: Partial<Record<EdgeKind, string[]>> = {};
  for (const kind of ["power", "air", "water"] as const) {
    const srcs = new Set(edges.filter((e) => e.kind === kind && e.to === id).map((e) => e.from));
    const mates = [
      ...new Set(
        edges
          .filter((e) => e.kind === kind && srcs.has(e.from) && e.to !== id && machines.has(e.to))
          .map((e) => e.to),
      ),
    ].sort();
    if (mates.length) out[kind] = mates;
  }
  return out;
}

const FEED_WORD: Record<string, string> = { power: "power", air: "air", water: "water" };

/** "shares power with Pump 2 · shares water with Pump 2" (names from the state), or "". */
export function sharedWords(shared: Partial<Record<string, string[]>>, name: (id: string) => string): string {
  return Object.entries(shared)
    .filter(([, ids]) => ids && ids.length)
    .map(([k, ids]) => `shares ${FEED_WORD[k] ?? k} with ${(ids as string[]).map(name).join(", ")}`)
    .join(" · ");
}

/** Is the factory clock inside one of its scheduled power cuts ("14:00"-"16:00", may wrap midnight)? */
export function inPowerCut(clock: string | null | undefined, cuts: [string, string][] | undefined): boolean {
  if (!clock || !cuts?.length) return false;
  const hm = clock.slice(11, 16);
  if (hm.length !== 5) return false;
  return cuts.some(([a, b]) => (a <= b ? hm >= a && hm < b : hm >= a || hm < b));
}
