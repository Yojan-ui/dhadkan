"""The machine-level digital twin: one machine, its parts, and what the readings say about each part.

The factory twin shows every machine as a dot; this is the close-up. The screen (web/src/machine/) draws
the machine from the same part shapes as the floor and colours each part by what the diagnosis says:

    fault     the diagnosis names this fault and this part carries it (red, pulsing)
    suspect   the machine is at watch or alarm, no fault is named yet, and this part can wear (amber)
    ok        nothing points at it (teal)

Which part carries which fault is fixed knowledge, not a model's guess, and it is the only new "data"
here: PARTS lists, per machine shape, the parts the screen draws and the faults.yaml keys each can carry.
Everything else (readings, trend, forecast, card, trace, records) is read from what already exists.
"""

from typing import Any

# faults.yaml keys: bearing_wear, misalignment, imbalance, belt_slip, cavitation, motor_winding, looseness
_MOTOR = {"id": "motor", "en": "motor", "hi": "मोटर", "faults": ["motor_winding"], "wears": False}
_BRG_DE = {"id": "bearing_de", "en": "drive-end bearing", "hi": "ड्राइव साइड बेयरिंग", "faults": ["bearing_wear"], "wears": True}  # fmt: skip
_BRG_NDE = {"id": "bearing_nde", "en": "fan-end bearing", "hi": "पंखे साइड बेयरिंग", "faults": ["bearing_wear"], "wears": True}  # fmt: skip
_BELT = {"id": "belt", "en": "V-belt", "hi": "वी-बेल्ट", "faults": ["belt_slip"], "wears": True}
_BASE = {"id": "base", "en": "base and bolts", "hi": "बेस और बोल्ट", "faults": ["looseness"], "wears": False}
_COUPLING = {"id": "coupling", "en": "coupling / shaft", "hi": "कपलिंग / शाफ़्ट", "faults": ["misalignment"], "wears": False}  # fmt: skip

PARTS: dict[str, list[dict[str, Any]]] = {
    "pump": [
        _MOTOR,
        _BRG_DE,
        _BRG_NDE,
        _COUPLING,
        {
            "id": "impeller",
            "en": "impeller",
            "hi": "इम्पेलर",
            "faults": ["imbalance", "cavitation"],
            "wears": True,
        },
        {"id": "volute", "en": "pump casing", "hi": "पंप केसिंग", "faults": ["cavitation"], "wears": False},
        {"id": "inlet", "en": "suction pipe", "hi": "सक्शन पाइप", "faults": ["cavitation"], "wears": False},
        _BASE,
    ],
    "motor": [  # the blower
        _MOTOR,
        _BRG_DE,
        _BRG_NDE,
        _BELT,
        {"id": "pulleys", "en": "pulleys", "hi": "पुली", "faults": ["misalignment"], "wears": False},
        {"id": "wheel", "en": "blower wheel", "hi": "ब्लोअर व्हील", "faults": ["imbalance"], "wears": True},
        {
            "id": "housing",
            "en": "blower housing",
            "hi": "ब्लोअर हाउसिंग",
            "faults": ["looseness"],
            "wears": False,
        },
        _BASE,
    ],
    "loom": [
        {**_MOTOR, "en": "drive motor", "hi": "ड्राइव मोटर"},
        _BRG_DE,
        _BRG_NDE,
        _BELT,
        {"id": "flywheel", "en": "flywheel", "hi": "फ्लाईव्हील", "faults": ["imbalance"], "wears": False},
        {
            "id": "crank",
            "en": "crank shaft",
            "hi": "क्रैंक शाफ़्ट",
            "faults": ["misalignment", "looseness"],
            "wears": True,
        },
        {"id": "frame", "en": "frame", "hi": "फ्रेम", "faults": ["looseness"], "wears": False},
    ],
    "mill": [
        _MOTOR,
        _BRG_DE,
        _BRG_NDE,
        _BELT,
        {"id": "pulleys", "en": "pulleys", "hi": "पुली", "faults": ["misalignment"], "wears": False},
        {
            "id": "stone",
            "en": "grinding stone",
            "hi": "चक्की का पत्थर",
            "faults": ["imbalance"],
            "wears": True,
        },
        {"id": "stand", "en": "stand", "hi": "स्टैंड", "faults": ["looseness"], "wears": False},
    ],
}

SUSPECT_STATES = ("watch", "alarm", "early_match")


def parts_for(shape: str, fault: str | None, status: str | None) -> list[dict[str, Any]]:
    """The parts of one machine shape, each with health: fault | suspect | ok (see the module docstring)."""
    out = []
    for p in PARTS.get(shape, PARTS["pump"]):
        if fault and fault in p["faults"]:
            health = "fault"
        elif not fault and status in SUSPECT_STATES and p["wears"]:
            health = "suspect"
        else:
            health = "ok"
        out.append({"id": p["id"], "name": {"en": p["en"], "hi": p["hi"]}, "faults": list(p["faults"]),
                    "wears": p["wears"], "health": health})  # fmt: skip
    return out


def summary(live: Any, mid: str, lang: str | None = None) -> dict[str, Any]:
    """Everything the machine twin screen needs that the live state does not already carry."""
    from . import prove

    c = live.c
    m = c.machines[mid]
    lang = lang or c.factories[m["factory"]]["language"]
    rank = next((r for r in live.ranking() if r["machine_id"] == mid), {})
    card = live.alerts.card(mid, lang)
    fault = (card or {}).get("fault") or rank.get("known_fault")
    feed = getattr(getattr(live, "brain", None), "feed", None)
    is_live = bool(feed is not None and feed.is_live(mid))
    brain = getattr(live, "brain", None)
    trace: dict[str, Any] = {"cases": []}
    if brain is not None:
        try:
            trace = brain.planner_trace(None, mid, limit=2)
        except Exception:  # the trace is a courtesy; the screen works without it
            trace = {"cases": [], "error": "trace unavailable"}
    records = [
        {"id": r["id"], "record": r["record"], "sha256": r["sha256"]} for r in prove.records(live, mid)
    ]
    return {
        "machine": {
            **{k: m.get(k) for k in ("id", "factory", "name", "name_local", "type", "shape", "motor_hp")},
            "factory_name": c.factories[m["factory"]].get("name"),
            "nominal_rpm": c.cfg.get("nominal_rpm", {}).get(m["type"]),  # ASSUMED nameplate speed
            "rpm_is_assumed": True,
        },
        "label": "LIVE" if is_live else "DEMO",  # the simulated cluster replays real recordings
        "status": rank.get("status", "no_data"),
        "risk": rank.get("risk"),
        "days_rising": rank.get("days_rising", 0),
        "fault": fault,
        "parts": parts_for(m.get("shape", "pump"), fault, rank.get("status")),
        "card": card,
        "card_text": live.alerts.text(mid, lang) if card else None,
        "trace": trace,
        "records": records,
        "lang": lang,
    }
