"""The factory floor's links: power, air, water and material (upstream -> downstream), from data/sim/plant.json.

All of it is a SIMULATED layout for the demo (positions, wiring, which machine feeds which). It answers three
questions for the 3D floor and the machine panel:

- downstream(mid): what runs out of work and stops when this machine stops (material edges only), by depth
- shared(mid): the machines on the same distribution panel, compressor or water source
- whatif(cfg): for every machine, what it stops and the breakdown estimate alone and with what it stops
  (server/costs.cascade, numbers only from data/sim/costs.json)

Nothing here reads a sensor or controls a machine.
"""

import json
from collections import deque
from functools import cache
from typing import Any

from . import costs
from .config import PLANT

KINDS = ("power", "air", "water", "material")
LABEL = "simulated layout"


@cache
def load() -> dict[str, Any]:
    return json.loads(PLANT.read_text(encoding="utf-8"))


def _factory_of(mid: str) -> dict[str, Any] | None:
    for f in load()["factories"].values():
        if mid in f["machines"] or mid in f["utilities"]:
            return f
    return None


def edges(fid: str) -> list[tuple[str, str, str]]:
    f = load()["factories"].get(fid)
    return [(a, b, k) for a, b, k in f["edges"]] if f else []


def downstream(mid: str) -> list[dict[str, Any]]:
    """Nodes that stop when `mid` stops, breadth first along material edges: [{id, depth, machine}]."""
    f = _factory_of(mid)
    if f is None:
        return []
    nxt: dict[str, list[str]] = {}
    for a, b, k in f["edges"]:
        if k == "material":
            nxt.setdefault(a, []).append(b)
    seen, out, q = {mid}, [], deque([(mid, 0)])
    while q:
        n, d = q.popleft()
        for b in nxt.get(n, []):
            if b not in seen:
                seen.add(b)
                out.append({"id": b, "depth": d + 1, "machine": b in f["machines"]})
                q.append((b, d + 1))
    return out


def shared(mid: str) -> dict[str, list[str]]:
    """Other machines fed from the same panel / compressor / water source as `mid`, by kind."""
    f = _factory_of(mid)
    if f is None:
        return {}
    feeds: dict[str, set[str]] = {}
    for a, b, k in f["edges"]:
        if b == mid and k in ("power", "air", "water"):
            feeds.setdefault(k, set()).add(a)
    out: dict[str, list[str]] = {}
    for k, srcs in feeds.items():
        mates = sorted(
            {b for a, b, kk in f["edges"] if kk == k and a in srcs and b != mid and b in f["machines"]}
        )
        if mates:
            out[k] = mates
    return out


def whatif(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """For each machine in the cluster: what it stops and the breakdown estimate alone / with what it stops."""
    machines = {m["id"]: m for m in cfg["machines"]}
    out = {}
    for mid, m in machines.items():
        down = downstream(mid)
        stops = [d["id"] for d in down if d["machine"] and d["id"] in machines]
        est = costs.cascade(
            m["factory"],
            m["type"],
            [machines[s]["type"] for s in stops],
            None,
            cfg["service_hours"][m["type"]],
        )
        plan = costs.breakdown(m["factory"], m["type"], None, cfg["service_hours"][m["type"]])
        out[mid] = {
            "stops": stops,
            "stops_all": down,
            "shared": shared(mid),
            **est,
            "planned_saves_inr": plan["saved_inr"],
            "planned_saves_h": plan["downtime_avoided_h"],
        }
    return out


def payload(cfg: dict[str, Any]) -> dict[str, Any]:
    """What /api/plant (and /api/meta's 'plant') serves: the layout, its edges and the what-if table."""
    p = load()
    return {
        "note": p["_note"],
        "label": LABEL,
        "shed": p["shed"],
        "kinds": p["kinds"],
        "office": p.get("office"),
        "factories": {
            fid: {
                "process": f["process"],
                "machines": f["machines"],
                "utilities": f["utilities"],
                "conveyor": f.get("conveyor"),
                "edges": [{"from": a, "to": b, "kind": k} for a, b, k in f["edges"]],
            }
            for fid, f in p["factories"].items()
        },
        "whatif": whatif(cfg),
    }
