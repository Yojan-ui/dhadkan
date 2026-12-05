"""The simulated plant layout: what one machine stopping takes with it, and that its rupees are costs.json's."""

import json

from server import costs, plant
from server.config import DATA


def test_every_edge_names_a_real_machine_or_utility():
    p = plant.load()
    machines = {
        m["id"]: m
        for m in json.loads((DATA / "sim" / "cluster.json").read_text(encoding="utf-8"))["machines"]
    }
    assert "SIMULATED" in p["_note"]
    for fid, f in p["factories"].items():
        for u in f["utilities"]:
            assert u in p["utilities"]
        for e in f["edges"]:
            assert e["kind"] in p["_kinds"]
            for end in (e["from"], e["to"]):
                assert end in f["utilities"] or machines.get(end, {}).get("factory") == fid, (fid, end)


def test_cascade_follows_material_and_air_downstream():
    c = plant.cascade("C-F1")  # the blower that lifts grain to the mill
    assert c["stops"] == ["C-G1", "C-F2"]
    assert plant.cascade("C-F2")["stops"] == []  # last before dispatch: nothing else stops
    assert plant.cascade("A-F1")["stops"] == ["A-G1"]


def test_a_standby_pump_means_nothing_else_stops():
    c = plant.cascade("A-P1")
    assert c["covered_by"] == ["A-P2"]
    assert c["stops"] == [] and c["extra_inr"] == 0
    assert plant.cascade("A-P2")["stands_in_for"] == ["A-P1"]


def test_rupees_come_from_costs_json_only():
    c = costs.load()
    k = plant.cascade("B-G1")
    own = costs.breakdown("B", "gearbox", None, 1.5)["breakdown_cost_inr"]
    assert k["own_inr"] == own
    idle = c["workers_idle"]["pump"] * 2  # it stops both test bays
    assert k["extra_inr"] == round(idle * c["wage_per_hour_inr"] * c["unplanned_downtime_hours"]["gearbox"])
    assert k["total_inr"] == k["own_inr"] + k["extra_inr"]
    assert "simulated" in k["label"]


def test_summary_has_a_cascade_for_every_machine():
    s = plant.summary()
    assert set(s["cascade"]) == {
        m for f in s["factories"].values() for e in f["edges"] for m in (e["from"], e["to"]) if "-" in m
    }
    assert plant.cascade("nope") is None
