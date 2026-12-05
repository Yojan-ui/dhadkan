"""The cascade estimate: what one machine stops downstream and what that adds, from costs.json numbers only,
on a layout that says it is simulated."""

import json

from server import costs, plant
from server.config import CLUSTER, COSTS, PLANT


def cfg() -> dict:
    return json.loads(CLUSTER.read_text(encoding="utf-8"))


def test_plant_layout_is_labelled_simulated_and_names_only_real_machines():
    p = json.loads(PLANT.read_text(encoding="utf-8"))
    assert p["_note"].startswith("SIMULATED layout, for the demo")
    ids = {m["id"] for m in cfg()["machines"]}
    for f in p["factories"].values():
        assert set(f["machines"]) <= ids
        nodes = set(f["machines"]) | set(f["utilities"])
        for a, b, kind in f["edges"]:
            assert a in nodes and b in nodes and kind in plant.KINDS
        assert all(u["kind"] in p["kinds"] for u in f["utilities"].values())  # every utility is scenery


def test_downstream_follows_material_edges_only_breadth_first():
    down = plant.downstream("C-F1")
    assert [d["id"] for d in down] == ["C-G1", "C-F2", "C-out"]
    assert [d["depth"] for d in down] == [1, 2, 3]
    assert plant.downstream("C-F2") == [{"id": "C-out", "depth": 1, "machine": False}]
    assert plant.downstream("A-P1") == []  # duty / standby pumps: one stopping stops nothing
    assert plant.downstream("unknown") == []


def test_shared_feeds():
    assert plant.shared("A-P1") == {"power": ["A-P2"], "water": ["A-P2"]}
    assert plant.shared("C-P1") == {}  # its own panel and tank


def test_cascade_uses_only_costs_json_numbers():
    c = json.loads(COSTS.read_text(encoding="utf-8"))
    r = costs.cascade("C", "fan", ["gearbox", "fan"], None, service_h=0.75)
    down = c["unplanned_downtime_hours"]["fan"]
    alone = down * (c["output_per_hour_inr"]["C"] + c["workers_idle"]["fan"] * c["wage_per_hour_inr"])
    extra = down * (c["workers_idle"]["gearbox"] + c["workers_idle"]["fan"]) * c["wage_per_hour_inr"]
    assert r["alone_inr"] == round(alone) == costs.breakdown("C", "fan", None, 0.75)["breakdown_cost_inr"]
    assert r["extra_idle_inr"] == round(extra)
    assert r["with_stops_inr"] == round(alone) + round(extra)
    assert r["machines_stopped"] == 2
    assert "simulated layout" in r["basis"] and "costs.json" in r["basis"]


def test_cascade_with_nothing_downstream_equals_the_machine_alone():
    r = costs.cascade("A", "pump", [], None, 1.0)
    assert r["with_stops_inr"] == r["alone_inr"] and r["extra_idle_inr"] == 0


def test_whatif_table_covers_every_machine():
    w = plant.whatif(cfg())
    assert set(w) == {m["id"] for m in cfg()["machines"]}
    assert w["C-F1"]["stops"] == ["C-G1", "C-F2"]
    assert w["C-F1"]["with_stops_inr"] > w["C-F1"]["alone_inr"]
    assert w["A-G1"]["planned_saves_inr"] == costs.breakdown("A", "gearbox", None, 1.5)["saved_inr"]


def test_api_serves_the_plant(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import create_app

    c = TestClient(create_app(tmp_path / "node.db", tmp_path / "reg.db", stream=False))
    p = c.get("/api/plant").json()
    assert p["label"] == "simulated layout" and "C-F1" in p["whatif"]
    assert c.get("/api/meta").json()["plant"]["factories"]["C"]["edges"]
    m = next(x for x in c.get("/api/state").json()["machines"] if x["id"] == "C-F1")
    assert set(m["cascade"]) == {"stops", "rupees_at_risk_with_stops"}
