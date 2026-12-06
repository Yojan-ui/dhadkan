# The owner's phone as the sensor (no hardware)

Goal: a factory with no ESP32 node can still use Dhadkan. The owner scans a sticker on the machine, puts the
phone on the motor for 10 seconds, and the recording goes through the same pipeline as every other reading
(baseline -> detectors -> health -> the planner). Yojan said "go" on 6 Dec 2026, so this file is the short
plan of what was built, not a proposal.

## What was built

| Piece | Where | Notes |
|---|---|---|
| Phone check page (PWA) | `/record` (`web/src/screens/PhoneCheck.tsx`) | pick the machine by sticker or list; "place the phone on the motor"; 10 s of microphone (browser processing off: no echo cancellation, noise suppression or auto gain) and accelerometer (DeviceMotion, the real sample rate is measured and sent); level meter; "too noisy / too quiet / phone moved" checks before upload; offline queue in IndexedDB, resent oldest first |
| Sticker sheet | `/record/stickers` | one QR per machine, printable; opens `/record?m=<id>#t=<token>`. The token is in the URL fragment, so it never reaches server logs |
| Upload | `POST /api/ingest/reading` with a `phone` block | signed with HMAC like every device (`server/devicekeys.py`); the phone gets its session key from `POST /api/phone/session` with the sticker token (or an owner / Demo mode login) |
| Phone baseline | `server/phone.py`, `server/live_feed.py` | the first 3 clean checks are that machine's normal, learned from that phone's microphone. Each 10 s check is cut into five 2 s windows, so 3 checks give the detector the 15 rows it needs (`edge/detectors.MIN_ROWS` = 10). A check from a different phone is scored but marked "different phone" |
| Agent | `server/planner/tools.py` | `request_rerecord` adds the machine's `/record` link when `PUBLIC_BASE_URL` is set; a phone check on a machine with an open case goes to the planner as `owner_voice_note` with its score, which lifts the hold on the visit question |
| Daily reminder | `server/phone.py` `PhoneChecks.tick` | once a day after `DHADKAN_REMINDER_HOUR` (default 9, server local time), the owner of each factory gets one message listing that factory's phone-checked machines that are flagged, with their links. Simulated machines never trigger a real message |
| Fan trial | `/record/trial` + `tools/fan_trial.py` | learn (3 checks), 5 healthy checks, tape a coin to one blade, 5 more checks. `.\dev.ps1 fan-trial` writes the catch rate and false alarms to `docs/FAN_TRIAL.md`, which stays blank until it is run |
| Labels | command centre, recorder, README | phone-fed machines show **LIVE (phone)**; the accelerometer rate limit is stated where the reading is shown |

## Honest limits

* Phone accelerometers through the browser report at roughly 60-200 Hz (it depends on the phone and browser;
  the page measures and records the real rate). That is far too slow for bearing or gear tones, so the
  accelerometer is used only to check the phone stayed still, and its RMS is shown. **The score comes from
  the microphone.**
* A normal learned from 3 checks is a short learning period. It is labelled "normal learned from 3 phone
  checks" wherever it shows.
* Each check needs a person to place the phone. Placement changes the sound; the page asks for the same spot
  every time.
* Microphone and motion sensors need HTTPS on a phone: use `.\dev.ps1 tunnel` (or ngrok), or open the page
  on the same machine as `http://localhost`.
* No catch rate is claimed until `docs/FAN_TRIAL.md` is filled by a real run.
