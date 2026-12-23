"""Demo-mode curveballs (Agentic plan A2): DEMO surprises the agent has to re-plan around, live.

Each one is an input the system would get from the real world, sent through the same path a real one takes, so the
planner re-plans on it and the trace says why:

  machine_stopped  the Demo-mode machine's readings now say it is off (RMS below its off level): the alarm is held,
                   no fault alarm, no WhatsApp. An observation of a stopped machine; nothing here stops a machine.
  sensor_muted     its readings stop arriving (the phone or sensor went quiet): "sensor lost, not machine stopped";
                   the owner is asked to check the phone or sensor.
  mechanic_no      the booked mechanic replies "2" (cannot come) on WhatsApp, also after saying yes: the agent
                   excludes them and finds another; the owner is told.
  part_out_of_stock  the MOCK dealer has run out of the part the owner was asked about (or has already ordered): the
                   order or the question is taken back, the agent finds it elsewhere and asks the owner again.
  owner_wait       the owner replies "2" (later) to the alert: the case schedules a re-check and asks again then, or
                   sooner if it gets worse.
  resume           readings from a running machine again (undoes machine_stopped / sensor_muted).

Every result is labelled DEMO. The replies are posed only on the dry-run provider or the demo mechanic's +0
number (the same rule as /api/wa/simulate): a demo never poses as a real person on a real account.
"""

import uuid
from typing import Any

KINDS = ("mechanic_no", "part_out_of_stock", "machine_stopped", "sensor_muted", "owner_wait", "resume")
MISSED = 6  # readings a quiet sensor has missed before it counts as lost (the heartbeat)


class Refused(Exception):
    """The curveball cannot apply now (HTTP 409 with this message)."""


def apply(live: Any, kind: str, phones: dict[str, str | None], simulated_ok: Any) -> dict[str, Any]:
    """Run one curveball on the Demo-mode machine. `phones` are the factory's owner / mechanic numbers;
    `simulated_ok(phone)` says whether that number may be posed (dry-run provider or a demo number)."""
    if kind not in KINDS:
        raise Refused(f"unknown curveball {kind!r}; one of {', '.join(KINDS)}")
    brain = getattr(live, "brain", None)
    mid = live.demo.get("machine")
    if brain is None or not mid:
        raise Refused("start Demo mode first: the curveballs act on its machine")
    m = live.c.machines[mid]
    out: dict[str, Any] = {"kind": kind, "machine": mid, "label": "DEMO"}
    if kind in ("machine_stopped", "sensor_muted", "resume"):
        live.demo["stopped"] = kind == "machine_stopped"
        live.demo["muted"] = kind == "sensor_muted"
        payload: dict[str, Any] = {"curveball": kind, "simulated": True}
        if kind == "machine_stopped":
            payload |= {"operating_state": "off"}
        elif kind == "sensor_muted":
            payload |= {"sensor": "lost", "missed_readings": MISSED}
        else:
            payload |= {"operating_state": "loaded", "sensor": "ok"}
        got = brain.ingest("health_change", machine=mid, factory=m["factory"], source="demo",
                           idem=f"curveball:{kind}:{uuid.uuid4().hex[:8]}", payload=payload)  # fmt: skip
        live.version += 1
        return out | {"decision": (got or {}).get("decision"), "effects": (got or {}).get("effects")}
    loop = brain.modules.modules.get("repair")
    if kind == "part_out_of_stock":  # a dealer's word: the dealers are MOCK, nobody is posed
        with brain.lock:
            case = brain.store.open_case(mid)
            why = "the repair loop is off (DHADKAN_REPAIR_LOOP=0)" if loop is None else loop.replans.no_part_to_lose(case)  # fmt: skip
            if why:
                raise Refused(why)
            lost = loop.replans.question(case["id"])["payload"]
        got = brain.ingest("part_out_of_stock", case_id=case["id"], machine=mid, factory=m["factory"], source="demo",
                           idem=f"curveball:{kind}:{case['id']}:{lost['dealer']}:{lost['part']}",
                           payload={"part": lost["part"], "dealer": lost["dealer"], "label": "DEMO"})  # fmt: skip
        live.version += 1
        return out | {"decision": (got or {}).get("decision"), "queued": bool((got or {}).get("queued"))}
    role = "mechanic" if kind == "mechanic_no" else "owner"
    phone = phones.get(role)
    if not phone:
        raise Refused(f"no {role} phone for factory {m['factory']}")
    if not simulated_ok(phone):
        raise Refused(f"the {role}'s reply is posed only with the dry-run provider (DHADKAN_DRY_RUN=1) or a demo "
                      f"number: reply 2 on the {role}'s phone instead")  # fmt: skip
    if kind == "mechanic_no":
        cases = brain.store.cases(mid, open_only=True)
        if loop is not None and any(loop.replans.choosing(c["id"]) for c in cases):
            raise Refused("the agent is still choosing: press it again in a moment")
        jobs = [j for c in cases for j in brain.desk.jobs(c["id"])]
        if any(j["status"] == "on_the_way" for j in jobs):
            raise Refused("the mechanic is already on the way")
        if not any(j["status"] in ("sent", "accepted") for j in jobs):
            raise Refused("no mechanic has the job yet: press it after the owner says 1")
    elif not any(a["machine"] == mid and a["kind"] == "alert" and not a.get("reply")
                 for a in live.alerts.notifier.recent(50)):  # fmt: skip
        raise Refused("no alert is waiting for the owner's answer")
    got = live.alerts.on_message(phone, "2")
    brain.settle()
    live.version += 1
    return out | {"handled": got}
