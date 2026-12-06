"""The owner's phone as the sensor: no hardware in the shed, a 10-second check from the phone instead.

    GET  /api/phone/machines             the machines a phone can check, with their phone state
    POST /api/phone/session              {machine, device, token}: a signing key for this phone and machine
    GET  /api/phone/stickers             one QR sticker per machine (owner or Demo mode)
    GET  /api/phone/checks/{machine}     the latest phone checks of one machine
    GET  /api/phone/trial/{trial}        the fan trial's checks and what they add up to (tools/fan_trial.py)
    GET  /api/phone/reminder             today's reminder, without sending it (owner or Demo mode)
    POST /api/phone/reminder             send today's reminder now (owner or Demo mode)

The check itself is POST /api/ingest/reading with a "phone" block (server/ingest.py), signed like every other
device with the key /api/phone/session gives. A sticker carries a token (HMAC of the machine id with this
server's sticker secret) in the URL fragment, so the token never reaches a server log.

What one check does (PhoneChecks.check):
  * the first 3 clean checks on a machine are its normal, learned from that phone's microphone
    (LiveFeed.start with source "phone"). Each 10 s check is cut into five 2 s windows, one reading each,
    so 3 checks give the detector 15 rows (edge/detectors.MIN_ROWS is 10). After that a check's score is the
    median of its windows' scores against that normal (1.0 = the machine's alarm level);
  * a check from another phone than the one that learned the normal is scored but marked "other_phone";
  * the accelerometer (DeviceMotion) is used only to refuse a check where the phone moved. Phone browsers
    report it at roughly 60-200 Hz, far too slow for bearing or gear tones: it is never part of the score;
  * on a machine with an open case the score goes to the planner as owner_voice_note, so a fresh recording
    the planner asked for (request_rerecord) lifts the hold on the visit question.

Once a day after DHADKAN_REMINDER_HOUR (server local time, default 9) the owner of each factory gets one
message listing that factory's phone-checked machines that are flagged, with their check links. Machines the
simulator feeds never cause a real message.
"""

import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime
from typing import Any
from urllib.parse import quote

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, regional
from .devicekeys import KEYS
from .notify import env

CHECK_S = 10.0
MIN_CHECK_S = 8.0  # a shorter upload is refused (the page records 10 s)
WINDOW_S = 2.0  # edge/summary.MIN_SECONDS
WINDOWS = int(CHECK_S // WINDOW_S)
BASELINE_CHECKS = 3
LIVE_PHONE = "LIVE (phone)"
ACCEL_NOTE = ("the phone's accelerometer reports about 60-200 Hz through the browser (rate measured per check): it only "
              "checks that the phone stayed still; the score comes from the microphone")  # fmt: skip
FLAGGED = ("measure_again", "monitor", "inspect", "maintenance", "urgent_owner_attention")
REMINDER_HOUR = 9

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, machine TEXT, device TEXT, seq INTEGER, ts REAL, state TEXT, risk REAL,
  flagged INTEGER, window_risks TEXT, quality TEXT, motion TEXT, other_phone INTEGER, trial TEXT, phase TEXT,
  n INTEGER, UNIQUE(device, seq));
CREATE TABLE IF NOT EXISTS phone_meta (k TEXT PRIMARY KEY, v TEXT);
"""

REMIND = regional.fill({
    "en": "Dhadkan daily check: please check these machines with your phone today, 10 seconds each.",
    "hi": "धड़कन रोज़ की जाँच: आज इन मशीनों को फ़ोन से जाँचें, हर एक 10 सेकंड।",
    "hi_latn": "Dhadkan roz ki jaanch: aaj in machines ko phone se check karo, har ek 10 second.",
    "mr": "धडकन रोजची तपासणी: आज या मशीन फोनने तपासा, प्रत्येकी 10 सेकंद.",
    "gu": "ધડકન રોજની તપાસ: આજે આ મશીનો ફોનથી તપાસો, દરેક 10 સેકન્ડ.",
})  # fmt: skip
OPEN_LINK = regional.fill({
    "en": "Or open this link and hold the phone on the motor:",
    "hi": "या यह लिंक खोलें और फ़ोन मोटर पर रखें:",
    "hi_latn": "Ya yeh link kholo aur phone motor par rakho:",
    "mr": "किंवा ही लिंक उघडा आणि फोन मोटरवर ठेवा:",
    "gu": "અથવા આ લિંક ખોલો અને ફોન મોટર પર રાખો:",
})  # fmt: skip

ACTIVE: "PhoneChecks | None" = None  # this process's phone checks, for link_for (the planner's tools)


class Motion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    available: bool = False  # false: no motion sensor, or permission refused (iOS asks)
    rate_hz: float | None = Field(default=None, ge=0, le=2000)  # measured on the phone, not assumed
    n: int = Field(default=0, ge=0, le=100_000)
    rms: float | None = Field(default=None, ge=0, le=200)  # m/s^2, gravity removed
    moved: bool = False


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    phase: str = Field(pattern="^(learn|healthy|coin)$")
    n: int = Field(default=0, ge=0, le=50)


class PhoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motion: Motion = Motion()
    trial: Trial | None = None


class SessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine: str = Field(min_length=1, max_length=64)
    device: str = Field(min_length=1, max_length=64)
    token: str | None = Field(default=None, max_length=128)


def base_url(request: Request | None = None) -> str | None:
    """Where a phone reaches this server: PUBLIC_BASE_URL (a tunnel, set by npm run demo), else the request's."""
    got = env.get("PUBLIC_BASE_URL")
    if got:
        return got.rstrip("/")
    if request is None:
        return None
    base = str(request.base_url).rstrip("/")
    if request.headers.get("x-forwarded-proto") == "https" and base.startswith("http://"):
        base = "https://" + base[7:]  # a tunnel (cloudflared, ngrok) ends TLS before it reaches this server
    return base


def link_for(mid: str) -> str | None:
    """The machine's check link for a message (needs PUBLIC_BASE_URL: a phone cannot open 127.0.0.1)."""
    base = env.get("PUBLIC_BASE_URL")
    if ACTIVE is None or not base or mid not in ACTIVE.b.c.machines:
        return None
    return ACTIVE.link(mid, base.rstrip("/"))


def windows(audio: np.ndarray, sr: int) -> list[np.ndarray]:
    n = int(WINDOW_S * sr)
    return [audio[i * n : (i + 1) * n] for i in range(len(audio) // n)][:WINDOWS]


class PhoneChecks:
    def __init__(self, brain: Any) -> None:
        global ACTIVE
        self.b = brain
        self.db = brain.store.db
        self.db.executescript(SCHEMA)
        self.db.commit()
        ACTIVE = self

    # ------------------------------------------------------------------ stickers
    def _meta(self, k: str) -> str | None:
        r = self.db.execute("SELECT v FROM phone_meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def _set_meta(self, k: str, v: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO phone_meta (k, v) VALUES (?,?)", (k, v))
        self.db.commit()

    def secret(self) -> bytes:
        """DHADKAN_STICKER_SECRET from .env, else one made once and kept in this server's database (printed
        stickers keep working after a restart)."""
        got = env.get("DHADKAN_STICKER_SECRET") or self._meta("sticker_secret")
        if not got:
            got = secrets.token_hex(32)
            self._set_meta("sticker_secret", got)
        return got.encode()

    def token(self, mid: str) -> str:
        return hmac.new(self.secret(), f"sticker:{mid}".encode(), hashlib.sha256).hexdigest()[:32]

    def token_ok(self, mid: str, token: str | None) -> bool:
        return bool(token) and hmac.compare_digest(self.token(mid), str(token))

    def link(self, mid: str, base: str) -> str:
        return f"{base}/record?m={quote(mid)}#t={self.token(mid)}"

    def stickers(self, base: str) -> list[dict[str, Any]]:
        import segno

        out = []
        for mid, m in self.b.c.machines.items():
            url = self.link(mid, base)
            svg = segno.make(url, error="m").svg_inline(scale=4, dark="#000", light="#fff", border=2)
            out.append({"id": mid, "name": m["name"], "name_local": m.get("name_local"), "factory": m["factory"],
                        "type": m["type"], "url": url, "qr_svg": svg})  # fmt: skip
        return out

    # ------------------------------------------------------------------ state
    def is_phone(self, mid: str) -> bool:
        f = self.b.feed
        return f.is_live(mid) and (f.rows.get(mid) or {}).get("source") == "phone"

    def state(self, mid: str) -> dict[str, Any]:
        f = self.b.feed
        if not self.is_phone(mid):
            return {"phone": False, "checks": {"done": 0, "target": BASELINE_CHECKS}}
        st = f.status(mid)
        done = (
            min(BASELINE_CHECKS, st["progress"]["clips"] // WINDOWS)
            if st["state"] == "learning"
            else BASELINE_CHECKS
        )
        last = self.history(mid, last=1)
        return {"phone": True, "state": st["state"], "checks": {"done": done, "target": BASELINE_CHECKS},
                "device": st["device"], "learn_label": st["label"], "urgency": st["urgency"],
                "last": last[-1] if last else None}  # fmt: skip

    def machines(self) -> list[dict[str, Any]]:
        c = self.b.c
        return [{"id": mid, "name": m["name"], "name_local": m.get("name_local"), "factory": m["factory"],
                 "type": m["type"], "recorder": self.b.feed.is_live(mid) and not self.is_phone(mid),
                 **self.state(mid)} for mid, m in c.machines.items()]  # fmt: skip

    def history(self, mid: str, last: int = 20) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM phone_checks WHERE machine=? ORDER BY id DESC LIMIT ?", (mid, last)
        ).fetchall()
        return [self._row(r) for r in reversed(rows)]

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        d = dict(r)
        for k in ("window_risks", "quality", "motion"):
            d[k] = json.loads(d[k] or "null")
        d["flagged"], d["other_phone"] = bool(d["flagged"]), bool(d["other_phone"])
        return d

    # ------------------------------------------------------------------ one check
    def check(self, mid: str, audio: np.ndarray, sr: int, device: str, seq: int, ts: float | None,
              phone: PhoneIn) -> dict[str, Any]:  # fmt: skip
        b, f = self.b, self.b.feed
        if mid not in b.c.machines:
            raise KeyError(mid)
        if phone.motion.moved:
            raise ValueError("the phone moved during the check: place it on the motor and check again")
        if len(audio) < MIN_CHECK_S * sr:
            raise ValueError(f"a phone check is {CHECK_S:.0f} seconds; this one was {len(audio) / sr:.1f}")
        dup = self.db.execute("SELECT * FROM phone_checks WHERE device=? AND seq=?", (device, seq)).fetchone()
        if dup is not None:
            return self._out(mid, self._row(dup), duplicate=True)
        if f.is_live(mid) and not self.is_phone(mid):
            raise PermissionError("the live recorder feeds this machine; stop it there first")
        if not f.is_live(mid):
            f.start(mid, device, quick=True, target=BASELINE_CHECKS * WINDOWS, source="phone")
        learned_by = f.rows[mid].get("device")
        res = f.readings(mid, windows(audio, sr), device, seq, ts=ts)
        st = f.status(mid)
        risk = (
            res.get("risk") if st["state"] == "monitoring" and res.get("observation") != "learning" else None
        )
        flagged = risk is not None and risk >= 1.0
        tr = phone.trial
        cur = self.db.execute(
            "INSERT INTO phone_checks (machine, device, seq, ts, state, risk, flagged, window_risks, quality, motion,"
            " other_phone, trial, phase, n) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, device, seq, time.time(), res.get("observation"), risk, int(flagged),
             json.dumps(res.get("window_risks") or []), json.dumps(res.get("quality")),
             json.dumps(phone.motion.model_dump()), int(learned_by != device),
             tr.id if tr else None, tr.phase if tr else None, tr.n if tr else None),
        )  # fmt: skip
        self.db.commit()
        row = self._row(self.db.execute("SELECT * FROM phone_checks WHERE id=?", (cur.lastrowid,)).fetchone())
        if risk is not None and b.store.open_case(mid):  # the planner's fresh recording, or new evidence
            b.ingest("owner_voice_note", machine=mid, factory=b.c.machines[mid]["factory"], source="phone",
                     payload={"text": "", "risk": round(float(risk), 3), "channel": "phone_check", "check": row["id"]},
                     idem=f"phone_check:{device}:{seq}")  # fmt: skip
        return self._out(mid, row, duplicate=False)

    def _out(self, mid: str, row: dict[str, Any], duplicate: bool) -> dict[str, Any]:
        h = self.b.health.get(mid, {})
        return {"duplicate": duplicate, "check": row, "machine": mid, "name": self.b.c.machines[mid]["name"],
                "risk": row["risk"], "flagged": row["flagged"], "other_phone": row["other_phone"],
                "health": {k: h.get(k) for k in ("status", "urgency", "confidence")},
                "label": LIVE_PHONE, "accel_note": ACCEL_NOTE, **self.state(mid)}  # fmt: skip

    # ------------------------------------------------------------------ fan trial
    def trial(self, trial_id: str) -> dict[str, Any]:
        rows = [self._row(r) for r in self.db.execute(
            "SELECT * FROM phone_checks WHERE trial=? ORDER BY id", (trial_id,))]  # fmt: skip
        return summarise_trial(trial_id, rows)

    # ------------------------------------------------------------------ the daily reminder
    def flagged(self) -> dict[str, list[str]]:
        """Phone-checked machines that need another look, by factory."""
        out: dict[str, list[str]] = {}
        for mid, m in self.b.c.machines.items():
            if not self.is_phone(mid):
                continue
            urg = (self.b.health.get(mid) or {}).get("urgency")
            case = self.b.store.open_case(mid)
            asked = ((case or {}).get("context", {}).get("rerecord") or {}).get("status") == "asked"
            if urg in FLAGGED or asked:
                out.setdefault(m["factory"], []).append(mid)
        return out

    def reminder(self, base: str | None) -> list[dict[str, Any]]:
        """The messages today's reminder would send: one per factory with flagged phone-checked machines."""
        from .wa_loops import owner_phone

        alerts = self.b.live.alerts
        out = []
        for fac, mids in self.flagged().items():
            lang = alerts.owner_lang(mids[0])
            lines = [REMIND.get(lang, REMIND["en"])]
            for mid in mids:
                name = self.b.c.machines[mid].get("name_local") or self.b.c.machines[mid]["name"]
                lines.append(f"- {name}: {self.link(mid, base)}" if base else f"- {name}")
            out.append({"factory": fac, "machines": mids, "lang": lang, "to": owner_phone(alerts, fac, mids[0]),
                        "body": "\n".join(lines)})  # fmt: skip
        return out

    def send_reminder(self, base: str | None, now: float | None = None) -> list[dict[str, Any]]:
        alerts = self.b.live.alerts
        day = datetime.fromtimestamp(now if now is not None else time.time()).date().isoformat()
        sent = []
        for msg in self.reminder(base):
            a = alerts.notifier.send(machine=msg["machines"][0], factory=msg["factory"], severity="reminder",
                                     to=msg["to"], lang=msg["lang"], body=msg["body"], kind="phone_reminder")  # fmt: skip
            self._set_meta(f"reminded:{msg['factory']}", day)
            sent.append({**msg, "alert": a.get("id"), "status": a.get("status")})
        self.b.live.event("phone_reminder", factories=[m["factory"] for m in sent])
        return sent

    def tick(self, now: float | None = None) -> list[dict[str, Any]]:
        """Called about once a minute (server/app.Hub.loop): the day's reminder once its hour has come."""
        t = now if now is not None else time.time()
        d = datetime.fromtimestamp(t)
        try:
            hour = int(env.get("DHADKAN_REMINDER_HOUR") or REMINDER_HOUR)
        except ValueError:
            hour = REMINDER_HOUR
        if hour < 0 or d.hour < hour:  # a negative hour switches the reminder off
            return []
        day = d.date().isoformat()
        due = [f for f in self.flagged() if self._meta(f"reminded:{f}") != day]
        if not due:
            return []
        return [m for m in self.send_reminder(env.get("PUBLIC_BASE_URL"), now=t) if m["factory"] in due]


def summarise_trial(trial_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Catch rate (coin checks flagged) and false alarms (healthy checks flagged). Learning checks are not
    scored. Counts only, from the stored checks; nothing is filled in when a phase has no checks."""
    scored = {p: [r for r in rows if r["phase"] == p and r["risk"] is not None] for p in ("healthy", "coin")}
    caught = sum(r["flagged"] for r in scored["coin"])
    false = sum(r["flagged"] for r in scored["healthy"])
    return {"trial": trial_id, "checks": rows,
            "learn": sum(1 for r in rows if r["phase"] == "learn"),
            "healthy": {"n": len(scored["healthy"]), "flagged": false,
                        "risks": [round(r["risk"], 3) for r in scored["healthy"]]},
            "coin": {"n": len(scored["coin"]), "flagged": caught, "risks": [round(r["risk"], 3) for r in scored["coin"]]},
            "catch_rate": f"{caught}/{len(scored['coin'])}" if scored["coin"] else None,
            "false_alarms": f"{false}/{len(scored['healthy'])}" if scored["healthy"] else None,
            "machine": rows[0]["machine"] if rows else None,
            "devices": sorted({r["device"] for r in rows}),
            "accel_rate_hz": sorted({round(r["motion"]["rate_hz"]) for r in rows
                                     if r["motion"] and r["motion"].get("rate_hz")})}  # fmt: skip


def router(brain: Any) -> APIRouter:
    r = APIRouter(prefix="/api/phone")
    ph: PhoneChecks = brain.phone

    def known(mid: str) -> None:
        if mid not in brain.c.machines:
            raise HTTPException(404, "unknown machine")

    @r.get("/machines")
    def machines() -> dict[str, Any]:
        return {"machines": ph.machines(), "baseline_checks": BASELINE_CHECKS, "check_s": CHECK_S,
                "label": LIVE_PHONE, "accel_note": ACCEL_NOTE}  # fmt: skip

    @r.post("/session")
    def session(body: SessionIn, request: Request) -> dict[str, Any]:
        known(body.machine)
        if not ph.token_ok(body.machine, body.token):
            try:
                auth.owner_or_demo(request)
            except HTTPException as e:
                raise HTTPException(401, "scan the machine's sticker (its link carries the key)") from e
        return {**KEYS.issue(body.device, body.machine), "machine": body.machine,
                "name": brain.c.machines[body.machine]["name"], **ph.state(body.machine)}  # fmt: skip

    @r.get("/stickers", dependencies=[Depends(auth.owner_or_demo)])
    def stickers(request: Request) -> dict[str, Any]:
        base = base_url(request) or ""
        return {"base": base, "public": bool(env.get("PUBLIC_BASE_URL")), "stickers": ph.stickers(base)}

    @r.get("/checks/{machine}")
    def checks(machine: str, last: int = 20) -> dict[str, Any]:
        known(machine)
        return {
            "machine": machine,
            **ph.state(machine),
            "checks": ph.history(machine, max(1, min(last, 200))),
        }

    @r.get("/trial/{trial_id}")
    def trial(trial_id: str) -> dict[str, Any]:
        return ph.trial(trial_id[:32])

    @r.get("/reminder", dependencies=[Depends(auth.owner_or_demo)])
    def reminder_preview() -> dict[str, Any]:
        return {"messages": ph.reminder(env.get("PUBLIC_BASE_URL"))}

    @r.post("/reminder", dependencies=[Depends(auth.owner_or_demo)])
    def reminder_send() -> dict[str, Any]:
        return {"sent": ph.send_reminder(env.get("PUBLIC_BASE_URL"))}

    return r
