"""The machine-level twin: which part carries which fault is fixed knowledge, every part has a health,
and the endpoint assembles only what exists (no reading is invented, demo data is labelled)."""

import yaml
from fastapi.testclient import TestClient

from server import machine_twin
from server.app import create_app
from server.config import FAULTS


def test_parts_carry_only_known_faults_and_every_fault_lives_somewhere():
    keys = set(yaml.safe_load(FAULTS.read_text(encoding="utf-8"))["faults"])
    carried_anywhere: set[str] = set()
    for shape, parts in machine_twin.PARTS.items():
        carried = {f for p in parts for f in p["faults"]}
        assert carried <= keys, f"{shape}: unknown fault key {carried - keys}"
        carried_anywhere |= carried
        assert len({p["id"] for p in parts}) == len(parts)  # ids unique: the 3D model keys on them
    assert keys <= carried_anywhere, f"no part on any shape carries {keys - carried_anywhere}"
    pump = {f for p in machine_twin.PARTS["pump"] for f in p["faults"]}
    assert "belt_slip" not in pump and "cavitation" in pump  # a pump is direct-coupled; a loom has no water


def test_part_health_follows_the_diagnosis_then_the_status():
    named = {p["id"]: p["health"] for p in machine_twin.parts_for("pump", "bearing_wear", "alarm")}
    assert named["bearing_de"] == "fault" and named["bearing_nde"] == "fault"
    assert all(
        h == "ok" for k, h in named.items() if not k.startswith("bearing")
    )  # a named fault clears the rest
    unsure = {p["id"]: p["health"] for p in machine_twin.parts_for("loom", None, "watch")}
    assert unsure["belt"] == "suspect" and unsure["crank"] == "suspect" and unsure["frame"] == "ok"
    fine = machine_twin.parts_for("mill", None, "ok")
    assert {p["health"] for p in fine} == {"ok"}
    assert machine_twin.parts_for("no_such_shape", None, "ok")  # falls back to a pump, never empty


def test_endpoint_assembles_what_exists_and_labels_the_demo(tmp_path):
    c = TestClient(create_app(tmp_path / "node.db", tmp_path / "reg.db", stream=False))
    assert c.get("/api/machine/NOPE/twin").status_code == 404
    t = c.get("/api/machine/A-P1/twin").json()
    assert t["machine"]["id"] == "A-P1" and t["machine"]["shape"] == "pump"
    assert t["machine"]["rpm_is_assumed"] is True
    assert t["label"] == "DEMO"  # the simulated cluster, not a real factory
    assert [p["id"] for p in t["parts"]] == [p["id"] for p in machine_twin.PARTS["pump"]]
    assert t["records"] == [] and "cases" in t["trace"]
    assert t["card"] is None and t["card_text"] is None  # no readings yet: nothing invented
