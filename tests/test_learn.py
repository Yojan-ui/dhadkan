"""Learning from outcomes (Agentic plan A4, small version): a verified repair becomes a label; the next diagnosis on
the same kind of machine is ranked with it; demo labels never count as field evidence; rupees are never touched.
"""

import numpy as np

from server import learn
from server.planner import evaluate as ev
from server.planner.tools import Env, ToolBox


def world(tmp_path) -> ev.World:
    return ev.World(tmp_path, ev.PolicyLLM())


def label(
    w: ev.World, fault: str, outcome: str, source: str = "verified", machine: str = "C-G1", sig=None
) -> int:
    return learn.record(w.store, machine=machine, mtype="gearbox", case_id=f"{machine}#9", fault=fault, part=None,
                        outcome=outcome, source=source, sig=sig, repair_id=None)  # fmt: skip


def test_source_is_verified_only_for_real_recorder_readings():
    assert learn.source_of(["live", "live"], replay=False) == "verified"
    assert learn.source_of(["simulated"], replay=False) == "demo"
    assert learn.source_of(["live"], replay=True) == "demo"
    assert learn.source_of([], replay=False) == "demo"


def test_a_fixed_repair_raises_its_fault_and_a_failed_one_lowers_it(tmp_path):
    w = world(tmp_path)
    likely = ["misalignment", "bearing_wear", "gear_wear"]
    assert learn.vote(w.store, "C-G1", "gearbox", likely)["ranking"] == likely
    label(w, "gear_wear", "fixed")
    v = learn.vote(w.store, "C-G1", "gearbox", likely)
    assert v["ranking"][0] == "gear_wear" and v["changed"] and "gear_wear fixed" in v["summary"]
    label(w, "misalignment", "failed")
    assert learn.vote(w.store, "C-G1", "gearbox", likely)["ranking"][-1] == "misalignment"


def test_labels_on_another_type_do_not_count(tmp_path):
    w = world(tmp_path)
    learn.record(w.store, machine="C-F1", mtype="fan", case_id="C-F1#1", fault="gear_wear", part=None,
                 outcome="fixed", source="verified", sig=None, repair_id=None)  # fmt: skip
    v = learn.vote(w.store, "C-G1", "gearbox", ["bearing_wear"])
    assert v["ranking"] == ["bearing_wear"] and not v["matches"]


def test_a_signature_pointing_the_other_way_counts_for_nothing(tmp_path):
    w = world(tmp_path)
    label(w, "gear_wear", "fixed", sig=[1.0, 0.0])
    v = learn.vote(w.store, "C-G1", "gearbox", ["bearing_wear", "gear_wear"], sig=[-1.0, 0.0])
    assert v["ranking"] == ["bearing_wear", "gear_wear"] and not v["matches"]


def test_signature_is_unit_length_or_none():
    s = learn.signature(np.ones((3, 4)) * 2, np.ones((5, 4)))
    assert s is not None and abs(float(np.linalg.norm(s)) - 1) < 1e-3
    assert learn.signature(np.ones((3, 4)), np.ones((5, 4))) is None


def test_demo_labels_are_counted_apart(tmp_path):
    w = world(tmp_path)
    label(w, "gear_wear", "fixed", source="demo")
    label(w, "bearing_wear", "fixed", source="verified")
    assert learn.counts(w.store, mtype="gearbox") == {"verified": 1, "demo": 1}
    assert "(demo)" in learn.vote(w.store, "C-G1", "gearbox", ["bearing_wear"])["summary"]


def test_a_verified_repair_in_the_demo_factory_leaves_a_demo_label(tmp_path):
    w = world(tmp_path)
    ev._repair(w, fault=0.0)
    assert w.store.case("C-G1#1")["outcome"] == "repair_fixed"
    rows = w.store.labels(machine="C-G1")
    assert len(rows) == 1 and rows[0]["outcome"] == "fixed" and rows[0]["source"] == "demo"
    assert rows[0]["signature"] is not None  # the sound change before the repair was kept
    assert any(r["event"] == "label_learned" for r in w.store.audit("C-G1#1"))


def test_the_next_diagnosis_says_what_it_learned_and_keeps_rupees_out(tmp_path):
    w = world(tmp_path)
    label(w, "gear_wear", "fixed")
    box = ToolBox(Env(store=w.store, agent=w.agent, health_of=w.health.get, factory="C", event_idem="t"))
    out = box.dispatch("diagnose_fault", {"machine_id": "C-G1"})
    assert out["likely_faults"][0] == "gear_wear" and "learned: matches 1" in out["summary"]
    assert "inr" not in str(out["learned"]).lower() and "₹" not in str(out["learned"])
