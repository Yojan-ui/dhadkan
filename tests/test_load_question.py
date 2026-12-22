"""Changed work or a fault? (server/modules/load.py): the owner is asked before a machine that is mostly louder raises
an alarm."""

import numpy as np
import pytest

from edge.baseline import OWNER_LOAD, BaselineStore
from edge.detectors import AE_COL, MIN_ROWS
from edge.summary import DIM, S
from server import health
from server.maint.agent import RANK
from server.modules.load import HOLD_H
from tests.conftest import OWNER_A
from tests.test_baseline import OK, fault_row, normal_rows

MID = "A-P1"
ALARM = RANK["inspect"]


class Shop:
    """The real server; readings of chosen machines go straight to the brain's own tick."""

    def __init__(self, tmp_path, monkeypatch, phone=OWNER_A):
        from server import app as app_mod
        from server.owner_alerts import OwnerAlerts
        from tests.conftest import Recorder

        for k in ("DHADKAN_PHONE_A", "DHADKAN_MECHANIC_A", "DHADKAN_CC_WHATSAPP", "DHADKAN_LANG_A"):
            monkeypatch.delenv(k, raising=False)
        if phone:
            monkeypatch.setenv("DHADKAN_PHONE_A", phone)
        app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
        self.live, self.b = app.state.live, app.state.brain
        self.rec = Recorder()
        self.live.alerts = OwnerAlerts(self.live, tmp_path / "node.db", providers=(self.rec, self.rec))
        self.t = 0
        now = self.b.c.now
        monkeypatch.setattr(self.b.c, "now", lambda tick=None: now(self.t if tick is None else tick))
        self.rng = np.random.default_rng(0)

    def hear(self, rows):
        self.t += 1
        silence = np.zeros(16, dtype=np.float32)
        self.b.on_tick(
            self.t,
            {m: (silence, {"score": float(r[AE_COL]), "measured": (OK, r[:DIM])}) for m, r in rows.items()},
        )

    def learn(self, *mids):
        rows = normal_rows(40, 1)
        while any(self.b.base.machine(m)["state"] != "monitoring" for m in mids):
            self.hear(dict.fromkeys(mids, rows[self.t % 40]))

    def normal(self, louder=0.0):
        r = normal_rows(1, int(self.rng.integers(1000, 9999)))[0].copy()
        r[S.log_rms] += louder
        return r

    def run(self, n, louder=0.0):
        for _ in range(n):
            self.hear({MID: self.normal(louder)})

    def loud(self):
        """Louder, reading after reading, until Dhadkan would raise an alarm."""
        for _ in range(5):
            self.run(1, LOUDER)
            if self.b.health[MID]["mostly_loudness"]:
                return
        raise AssertionError("five louder readings and no alarm")

    @property
    def urgency(self):
        return self.b.health[MID]["urgency"]

    def question(self):
        got = self.b.store.db.execute("SELECT ref FROM mod_questions WHERE module='load'").fetchall()
        return got[-1]["ref"] if got else None

    def answer(self, n):
        return self.b.modules.replies.route(OWNER_A, f"{n} {self.question()}")

    def events(self, kind):
        return [e for e in self.b.store.events() if e["type"] == kind and e["machine"] == MID]


@pytest.fixture()
def shop(tmp_path, monkeypatch):
    s = Shop(tmp_path, monkeypatch)
    s.learn(MID)
    s.run(3)
    return s


LOUDER = 0.4  # 8 dB


def test_the_owner_is_asked_before_a_machine_that_is_only_louder_raises_an_alarm(shop):
    shop.loud()
    assert shop.b.health[MID]["mostly_loudness"] and shop.b.health[MID]["waiting_for"] == "load"
    assert RANK[shop.urgency] < ALARM and not shop.events("alarm")
    assert sum(shop.question() in m["text"] for m in shop.rec.sent) == 1
    todo = next(r for r in shop.b.recommendations() if r["machine"] == MID)
    assert "did its work change" in todo["action"]
    shop.run(1, LOUDER)
    assert sum(shop.question() in m["text"] for m in shop.rec.sent) == 1  # asked once


def test_yes_learns_the_new_work_next_to_the_old_and_a_fault_still_alarms(shop):
    shop.loud()
    assert shop.answer(1)["means"] == "changed"
    assert shop.urgency == "none"
    shop.run(MIN_ROWS, LOUDER)
    v = shop.b.base.versions(MID)[-1]
    assert (v["reason"], v["status"], v["approved_by"]) == (OWNER_LOAD, "active", "owner")
    assert not shop.events("alarm")
    shop.run(6, LOUDER)  # the new work
    assert shop.urgency == "none" and shop.b.base.history(MID, 1)[0]["risk"] < 1
    shop.run(6)  # the old work again
    assert shop.urgency == "none" and shop.b.base.history(MID, 1)[0]["risk"] < 1
    for i in range(3):  # a fault at the new work
        r = fault_row(3.0, i).copy()
        r[S.log_rms] += LOUDER
        shop.hear({MID: r})
    assert RANK[shop.urgency] >= ALARM and shop.events("alarm")


def test_no_raises_the_alarm_at_once(shop):
    shop.loud()
    shop.answer(2)
    assert RANK[shop.urgency] >= ALARM
    assert len(shop.events("alarm")) == 1


def test_silence_raises_the_alarm_after_a_shift_and_a_late_yes_drops_the_visit(shop):
    shop.loud()
    shop.run(round(HOLD_H / shop.b.c.cfg["tick_hours"]), LOUDER)
    assert RANK[shop.urgency] >= ALARM and shop.events("alarm")
    case = shop.b.store.open_case(MID)["id"]
    shop.answer(1)
    assert shop.urgency == "none"
    assert shop.b.store.case(case)["outcome"] == "resolved_without_action"
    assert not shop.b.store.approvals(case, status="requested")


def test_an_owner_without_a_number_gets_the_alarm_as_before(tmp_path, monkeypatch):
    s = Shop(tmp_path, monkeypatch, phone=None)
    s.learn(MID)
    s.run(3)
    s.loud()
    assert s.question() is None and RANK[s.urgency] >= ALARM


def test_a_failing_question_never_hides_an_alarm(shop, monkeypatch):
    monkeypatch.setattr(shop.b.modules.modules["load"], "_ask", lambda *a: 1 / 0)
    shop.loud()
    assert RANK[shop.urgency] >= ALARM


def test_two_kinds_of_work_are_two_normals_not_one_wide_one(tmp_path):
    st = BaselineStore(tmp_path / "b.db", detectors=["rms"])
    st.register("m", "pump", learning_days=1, now=0.0)
    for i, r in enumerate(normal_rows(30, 1)):
        st.observe("m", r, OK, ts=i * 4000.0, source="simulated")
    loud = normal_rows(12, 2)
    loud[:, S.log_rms] += 0.8
    t = 200_000.0
    ids = [st.observe("m", r, OK, ts=t + i, source="simulated")["id"] for i, r in enumerate(loud)]
    v = st.propose("m", ids, OWNER_LOAD, now=t + 100)
    assert st.loads("m") == [1]  # nothing changes before the owner's yes
    st.approve("m", v, "owner", "question:1")
    assert st.loads("m") == [2, 1]
    between = normal_rows(1, 3)[0]
    between[S.log_rms] += 0.4
    old, new = normal_rows(1, 4)[0], loud[0]
    risks = [st.observe("m", r, OK, ts=t + 200 + i, source="simulated")["risk"] for i, r in enumerate((old, new, between))]  # fmt: skip
    assert risks[0] < 1 and risks[1] < 1 and risks[2] > 1.5  # louder than one work, softer than the other
    hist = st.history("m")
    assert st.nearest("m", hist[-3]["id"]) == 1 and st.nearest("m", hist[-2]["id"]) == 2
    assert st.operating_state("m", last=1)["state"] == "loaded"


# ---------------------------------------------------------------- not this machine (found on the way)
def test_a_shed_that_gets_louder_together_is_seen_by_the_running_server(tmp_path, monkeypatch):
    s = Shop(tmp_path, monkeypatch)
    mids = [m for m, x in s.b.c.machines.items() if x["factory"] == "A" and m not in s.b.c.ims]
    s.learn(*mids)
    for _ in range(4):
        rows = {m: s.normal(0.3) for m in mids}
        for r in rows.values():  # one generator, heard by every sensor
            r[S.mel_mean] += 0.6
        s.hear(rows)
    assert all(s.b._shed_wide(m) for m in mids)
    assert all(RANK[s.b.health[m]["urgency"]] < ALARM for m in mids)


@pytest.mark.parametrize(("verdict", "alarms"), [("from", False), ("shed", False), ("own", True)])
def test_another_machines_sound_is_no_alarm_however_loud(verdict, alarms):
    from datetime import datetime

    rows = [
        {"risk": r, "agree": 3, "running": 1, "excluded": None, "after_gap": 0} for r in (0.5, 9.0, 9.0, 9.0)
    ]
    h = health.assess("m", rows, now=datetime(2026, 12, 22), source={"verdict": verdict, "why": "x"})
    assert (RANK[h.urgency] >= ALARM) is alarms
