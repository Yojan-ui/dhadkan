"""How the machines in each simulated factory depend on each other, and what one stopping would cost.

The layout is data/sim/plant.json (SIMULATED for the demo: utilities, material flow, standby pumps).
The rupees come only from data/sim/costs.json through the same numbers server/costs.py uses:

- `covered_by`: a standby machine that takes over (then nothing else stops); `stands_in_for`: the machine
  this one is the standby for.
- `stops`: every machine that has to stop when this one stops, following edges marked "stops": true
  downstream. A "standby" edge stops nothing (the standby machine takes over); utilities are passed
  through (a machine that feeds the compressor would stop what the compressor feeds) but never counted.
- `own_inr`: this machine's unplanned breakdown, as costs.breakdown prices it with no fault named yet
  (the line's output for its downtime plus its own idle workers; no part markup).
- `extra_inr`: the workers of the machines it stops, idle for the same downtime at the same wage. The
  line's output is already in `own_inr` (costs.json prices output per factory line), so it is not
  counted twice.
Nothing here is a measurement, and the UI says "estimate · simulated layout".
"""

import json
from collections import deque
from functools import cache
from typing import Any

from . import costs
from .config import DATA

PLANT = DATA / "sim" / "plant.json"
CLUSTER = DATA / "sim" / "cluster.json"


@cache
def load() -> dict[str, Any]:
    return json.loads(PLANT.read_text(encoding="utf-8"))


@cache
def _machines() -> dict[str, dict[str, Any]]:
    cl = json.loads(CLUSTER.read_text(encoding="utf-8"))
    return {m["id"]: m for m in cl["machines"]}


def downstream(factory: str, mid: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Machines that stop when `mid` stops, in the order the stop reaches them, and the edges it travels."""
    edges = load()["factories"].get(factory, {}).get("edges", [])
    machines = _machines()
    seen = {mid}
    order: list[str] = []
    via: list[dict[str, Any]] = []
    todo = deque([mid])
    while todo:
        cur = todo.popleft()
        for e in edges:
            if e["from"] != cur or not e.get("stops") or e["kind"] == "standby" or e["to"] in seen:
                continue
            seen.add(e["to"])
            via.append(e)
            todo.append(e["to"])
            if e["to"] in machines:
                order.append(e["to"])
    return order, via


def cascade(mid: str) -> dict[str, Any] | None:
    """What stopping `mid` takes with it, in machines and in rupees (estimate, simulated layout)."""
    m = _machines().get(mid)
    if m is None:
        return None
    c = costs.load()
    service_h = json.loads(CLUSTER.read_text(encoding="utf-8"))["service_hours"][m["type"]]
    own = costs.breakdown(m["factory"], m["type"], None, service_h)
    edges = load()["factories"][m["factory"]]["edges"]
    covered_by = [e["from"] for e in edges if e["kind"] == "standby" and e["to"] == mid]
    stands_in_for = [e["to"] for e in edges if e["kind"] == "standby" and e["from"] == mid]
    # a machine with a standby stops nothing else: the standby takes over its job
    stops, via = ([], []) if covered_by else downstream(m["factory"], mid)
    down = own["unplanned_downtime_h"]
    extra = sum(c["workers_idle"][_machines()[s]["type"]] for s in stops) * c["wage_per_hour_inr"] * down
    return {
        "machine": mid,
        "stops": stops,
        "via": via,
        "covered_by": covered_by,
        "stands_in_for": stands_in_for,
        "downtime_h": down,
        "own_inr": own["breakdown_cost_inr"],
        "extra_inr": round(extra),
        "total_inr": own["breakdown_cost_inr"] + round(extra),
        "label": "estimate · simulated layout · assumptions in costs.json",
    }


def summary() -> dict[str, Any]:
    """The whole layout for the 3D view, with every machine's cascade worked out."""
    p = load()
    return {
        "note": p["_note"],
        "kinds": p["_kinds"],
        "utilities": p["utilities"],
        "factories": p["factories"],
        "cascade": {mid: cascade(mid) for mid in _machines()},
    }
