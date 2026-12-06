# Dhadkan add-ons: plan

A plan only. Nothing in it is built yet; no code was written with it.

## Context

Dhadkan today is a breakdown alarm plus one gated agent: detect, ask, book, verify. The goal is a platform for small factories: 13 modules, one branch and one PR each, without breaking what exists. Nothing below is built yet.

**Baseline** (2 Dec 2026, commit `0085d4d`, macOS arm64, clean tree): `make test` exits 0. 682 Python tests passed, **0 skipped** (the zenodo clips are in `data/raw` here; without them `needs_recordings` tests skip), 8 web tests passed. 4 minutes. `make lint` not run yet. `.\dev.ps1` was not run (no Windows here); there is no CI in the repo, so Windows needs someone to run it.

## What the code says that changes the plan

Read, not run, unless marked. Items marked ★ decide the design.

1. ★ **"1" has several owners.** A numbered reply can be claimed by an alert (`owner_alerts.on_reply`), the planner (`planner/agent._answer`, `_open_approval`), the Twilio flow (`factory/flow._answer`) and the command centre (`cc_whatsapp.inbound`). `notifier.reply` gives a bare 1 to the newest unanswered alert, however old. Without routing, "1" to a data-sharing question could book a mechanic.
2. ★ **Open questions must point at a real case.** `planner/agent.py:301` (`_reply_case`) looks the case up; a module question with a made-up case id raises KeyError there.
3. ★ **Event types and gated kinds are closed lists.** `planner/events.py:30` and `maint/agent.py:76`. `brain._send_out` answers any unknown kind with `{"dry_run": True}` (lines 331, 340), and `act()` then marks the action done. A new paid or sharing action would look delivered without being sent.
4. ★ **A purchase approval does not name its part or dealer.** `act()` and Guardian G5 accept any approved `purchase` of that case, so the part ordered can differ from the part approved. Must be fixed before module 7.
5. ★ **More than one booking path exists.** maint (`approvals` table), and the older `messages.approved` path used by `fix.send_job`, `owner_alerts.decide` and `flow._book`. New modules use maint only; the older paths stay as they are.
6. ★ **Owner data already reaches a cloud LLM when `ANTHROPIC_API_KEY` is set.** `coverage.read_claude` sends whole papers; `wa_agent.compose` sends alert facts. Not asked per purpose, not revocable.
7. ★ **The audit is replicated to the cloud copy** (`maint/sync`), and the owner's text and notes already go into it. New audit rows carry ids, counts and hashes only.
8. ★ **Grounding is number-level.** It checks digits, so a date is three loose numbers, and the numbers 1, 2 and 3 are always allowed. Amounts in words are not checked. It covers planner text only; fixed-plan text is template text that is not validated.
9. **Hard-coded English already reaches owners:** every `_owner(...)` text in `maint/agent.py`, and `wa_loops` commands (hi, hi_latn, en only). `request_measurement` has 6 of 12 languages. The regional translations are marked as unreviewed drafts.
10. **Voice notes and photos are stored with no consent or retention limit** (`owner_alerts.py:529`, `:608`; `flow.py:529`, `:551`). Video messages are not parsed at all.
11. **Routes that decide without a login:** `/api/owner/decide`, `/api/alerts/reply`, `/api/repair/{mid}`, and the papers routes. The server binds to 127.0.0.1, but the ngrok and cloudflared tunnels publish it. `server/auth.py` reads tokens from the process environment only, so tokens put in `.env` do not switch demo login off.
12. **k-of-n exists but is fixed:** `health.assess` needs 2 of the last 3 readings. There is no baseline per operating state. `BaselineStore` takes only the 255-number audio row and 3 source labels.
13. **`README` is out of date:** it says no real WhatsApp has been sent and spoken alerts are not built. Real messages went out on 28 Nov through `tools/wa-web`, and `server/voice.py` exists. It also says 36 scenarios where RESULTS has 40. Corrected in PR 1.
14. `CLAUDE.md` says Windows only and never `make`. This Mac uses the Makefile and the request names `make test`, so macOS uses `make`; every target change goes into `dev.ps1` too. `CLAUDE.md` is left alone.

## Shared foundations (all in PR 1 unless noted)

**Plugin interface, `server/modules/`**

```
Module: name, version, label (LIVE | DEMO | MOCK)
  schema()  SQL, tables named mod_<name>_*    tools()   ToolSpecs, same shape as planner SPECS
  events()  types + handlers                  intents() owner / mechanic / dealer words, per language
  actions() outward kinds: gate, sender       router()  FastAPI routes
  daily(now) reminders                        screens() id, title, which view
```

- `registry.py` loads an explicit list, refuses a name collision with an existing tool, event, action or route, and refuses tool names containing a control word (same list as `tests/test_guardrails.py`). `DHADKAN_MODULES_OFF=khata,...` turns a module off. A module that fails to load is logged and skipped; alarms keep working.
- Existing features are wrapped, not moved (papers is the first wrapper).
- Data lives in `brain_maint.db` through the same `Store` connection and lock, so a module's rows and its audit rows commit to one database.

**Approval gate.** Reuse `MaintenanceAgent.act` (idempotent, queued offline, checked at creation and at send, audited). Three changes:
- `GATED` gains kinds from modules. Each gated approval stores a **hash of the exact payload** (part + dealer, or purpose + recipient + fields), checked at creation and at send. This also fixes item 4.
- Owner-scope questions (consent, scheme draft) use an id `mod:<module>:<factory>:<n>`, stored as `approvals.case_id`; `_reply_case` and `_open_approval` skip ids that are not cases.
- Unknown kinds raise `Unavailable` instead of returning a silent dry run. `autonomy` never covers a new kind.

**Reply routing, `modules/replies.py`.** One function called by all inbound paths (Meta, Twilio, wa-web, simulated phones).
- A module question always carries a 4-character ref: "1 K7Q2".
- If an alert or booking question is open for that phone, a bare number keeps its present meaning and **never** answers a module question.
- If only one module question is open, a bare number answers it. Two or more: Dhadkan replies with the list and refs and does nothing.
- Only an owner number in `.env`, or an onboarded one, can decide. Free text never approves.

**Consent core, `modules/consent.py`.** Grants are per factory, per purpose, per recipient, per data field, with an expiry; `allow()`, `revoke()` and an audit row for each use. Default deny. Modules 4, 5, 7, 8 need this before module 11, so the core ships in PR 1 and the screens and exports in PR 11. Cloud reading of papers becomes purpose `cloud_reading`; see decision D1.

**Grounded text, `modules/say.py`.** Owner text comes from one YAML file per module with all 12 languages (`diagnosis.LANGS`); a test fails on a missing language or placeholder. Every module message passes one validator built on `planner/grounding.check`, extended for:
- whole dates (ISO, dd-mm-yyyy, "12 Dec") matched as dates against tool results;
- ₹ as an amount, not just a matching digit;
- amounts in words (hundred, hazaar, lakh), refused unless sourced;
- option numbers limited to the options actually offered.

A failed check falls back to a template with no figures and is logged. New translations are drafts until a native speaker reviews them, and the PR says so.

**Labels.** `label: DEMO | MOCK | SYNTHETIC | LIVE` on every table row, API response and on screen. A message to an owner built from MOCK data says so.

**Offline.** Rules first. An LLM may only propose fields that code checks. The cloud-SDK ban in `test_guardrails.py` is extended to `server/modules/`.

**Auth.** New write routes use `auth.require`; `auth` learns to read `.env` through `notify.env`. Existing routes in item 11: decision D2.

## Modules

Every module: failing tests first, `server/modules/<name>/` (`__init__.py`, `store.py`, `tools.py`, `text.yaml`, `api.py`), `tests/test_mod_<name>.py`, guardrail cases in `tests/test_guardrails.py`, README "What doesn't work yet", RESULTS only through `edge/results_more.py`. Flows below show the owner's side; every question is numbered and carries a ref.

### 1. Module registry
- **Touch:** new `server/modules/{base,registry,gate,replies,consent,say}.py`, `planner/{events,tools,grounding,agent}.py`, `maint/{agent,store}.py`, `brain.py`, `app.py`, `owner_alerts.py`, `cc_whatsapp.py`, `factory/flow.py` (calls the router only), `auth.py`, `web/src/App.tsx` and a small module list page, README.
- **Data:** `mod_consent_grants(factory, purpose, recipient, fields, granted, expires, revoked, approval)`, `mod_consent_uses(grant, when, action, sha256)`; `approvals.payload_sha` (added column).
- **Flow:** none of its own. "permissions" lists what the owner has allowed; "revoke <ref>" ends one.
- **Tests:** collisions and control words refused; a broken module does not stop alarms; every "1" case above, in all inbound paths; payload changed after approval is refused at creation and at send; unknown kind is never "done"; 12 languages; date and word-amount grounding; all existing tests unchanged.
- **Demo data:** none.

### 2. Sensor-agnostic ingestion
- **Touch:** new `server/modules/sensors/` (`mqtt.py`, `csv.py`, `modbus.py` stub, `http` through the existing `/api/ingest`), `edge/states.py`, `edge/baseline.py`, `server/health.py`, `server/ingest.py`, `tools/sim_device.py`, `edge/false_alarms.py`, `edge/results_more.py`, Makefile and `dev.ps1` (`false-alarms`).
- **Data:** `mod_sensor_readings(id, machine, quantity, unit, value or features, source, device, seq, ts, state)`; `mod_sensor_states(machine, version, centres)`. Sources keep `live / upload / simulated` and add a channel (mqtt, http, csv, modbus). Vibration keeps the existing 255-number pipeline. Current and temperature are scalars with their own baseline per state; they do not go through the audio row.
- **Per-state baseline:** cluster by measured speed or load when available, otherwise by loudness and current. Unknown state: no score ("new operating condition"). A fallback to the single baseline when a cluster has too few readings (`MIN_ROWS`).
- **k-of-n:** today's 2 of 3 becomes a setting with the same default, so behaviour does not change until a measurement says so.
- **False alarms per machine per month:** alarm *episodes* after k-of-n, per machine-day observed, scaled to 30 days, on NASA IMS healthy stretches, with observed days shown beside each figure. The local IMS copy has few healthy bearings and three share a shaft with a failing one. DCASE clips are not a time series, so they give a per-reading rate only. No month-long field recording exists; the section says so.
- **Flow:** none new. Alerts say which sensor saw it, in the owner's language.
- **Tests:** MQTT (fake client), CSV with bad rows, units, duplicates, clock jumps; a state switch raises no alarm; a fault inside a state does; 2-of-3 gives exactly today's results; source label on every reading.
- **Demo data:** synthetic current and temperature, labelled SYNTHETIC. **Dependency:** `paho-mqtt` (pinned, optional; import only when configured). Modbus is an interface plus a MOCK.

### 3. Machine khata
- **Touch:** new `server/modules/khata/`, a hook on `repair_done` / `verify_result`, `coverage.read_document` reused for bills, `web/src/screens/Khata.tsx`.
- **Data:** `mod_khata_entries(id, factory, machine, ts, kind repair|part|downtime|other, amount_inr, hours, part, source, source_ref, sha256, status proposed|confirmed|corrected, label)`. Append-only; a correction is a new row.
- **Filled by:** agent actions (automatic, no ₹ unless a tool gave one), WhatsApp replies ("belt 260 rupaye"), bills through the papers pipeline. ₹ read from a bill is **proposed** until the owner confirms.
- **Flow:** "Bill: ₹1,240, bearing, Loom 1. 1 = add to khata, 2 = wrong, 3 = other machine." Monthly summary on the 1st, in the digest slot, respecting quiet hours. Sums only confirmed rows; lists unconfirmed ones separately.
- **Tests:** nothing counted until confirmed; the same bill twice is one entry; sums match rows; corrections keep history; grounding on the monthly text; 12 languages.
- **Demo data:** a demo khata for factory A, DEMO. Photo bills without a key are stored "not read".

### 4. Warranty and claim autopilot
- **Touch:** new `server/modules/claims/`, wraps `coverage.py` and `docs_api.py`; `prove.py` for the signed evidence.
- **Data:** `mod_claims(id, case, doc, kind, status draft|asked|sent|closed, deadline, pack_sha256)`, `mod_claim_reminders(doc, days_before, sent)`.
- **Flow:** reminders at 30, 7 and 1 days before a paper expires (proposed values). On a covered fault: "Claim pack ready (card, photo, sound report). 1 = make it, 2 = not now." Sending to the company is a second, gated question with the exact recipient; the pack goes to the **owner** first, and to the company only after "1".
- **Wear and tear:** a policy that excludes wear never produces "insurance covers this". Guard test over every template and every `FAULT_TERMS` fault marked gradual. The existing "if it burns, insurance covers that" line stays conditional on what the paper says.
- **Tests:** deadlines at time zone edges; expired, below-deductible, conditional; sensor evidence matches the signed record; nothing leaves without consent and approval; no "covered" for gradual faults.
- **Demo data:** the sample papers (already labelled). No company API: MOCK sender.

### 5. Voice and video diagnosis intake
- **Touch:** new `server/modules/intake/`, `notify/whatsapp.py` (parse video for Meta, Twilio, wa-web), `tools/wa-web/index.mjs`, `app._incoming`, reuses `folk.py` (Whisper, lexicon).
- **Data:** `mod_intake_media(id, case, kind, sha256, path, consent_grant, expires, deleted)`, `mod_intake_words(media, transcript, sound, fault, source)`. Media in `data/intake/` (git-ignored).
- **Flow:** "Keep this recording for the mechanic? 1 = yes, 30 days, 2 = no." Until yes, only the transcript and sound words are kept and the file is deleted after processing. Then **one** follow-up question chosen from a fixed, per-fault list. Existing recordings are not touched; see D3.
- **Video:** audio track extracted with PyAV (present on this Mac as a faster-whisper dependency; not in `requirements.txt`, so it gets pinned). Without it: stored only with consent, "not read". No image model looks at frames.
- **Tests:** no consent, no file on disk; revoke deletes; one question only; transcript numbers never become facts; owner's words stay a weak label; video without PyAV; 20 MB cap.
- **Demo data:** the existing synthetic TTS notes. Real accents are not evaluated.

### 6. Production-aware scheduling
- **Touch:** new `server/modules/schedule/`, extends `t_propose_slots` (wrap, do not fork), `onboard` profile fields.
- **Data:** `mod_orders(id, factory, item, qty, unit, due, machines, hours_needed, source, label)`; shifts and cuts stay in the profile.
- **Flow:** "Loom 1 visit: 1 = Sun 10:00 (no order lost), 2 = Tue 14:00 (in power cut), 3 = other." The choice becomes the booking approval through `ask_owner` / `book_job`. The owner can add or close an order by text; code confirms it back.
- **Tests:** order due before the slot, overnight shifts, off-days, cuts, past slots, no slot left; the fixed plan (no LLM) gives numbered slots too; picking a number books that exact technician and time; the rupee basis is shown as an assumption.
- **Demo data:** `data/demo/orders.json` until an owner enters their own. `costs.json` stays assumption.

### 7. Spare-parts autopilot
- **Touch:** new `server/modules/parts/`, `maint/tools.Parts` (wrap), `fix.parts_forecast`, A2A client for dealers.
- **Data:** `mod_part_forecast(machine, part, low, high, basis)`, `mod_quotes(case, dealer, part, status, text, label)`, `mod_part_checks(photo_sha, checklist, result)`.
- **Flow:** "Bearing 6205 for Loom 1 may be needed in 4-9 days (estimate). Ask 2 dealers for a price? 1 = yes, 2 = no." Asking shares machine and part with a dealer, so it needs consent and approval. A quote is shown as "dealer said" and never used as a grounded ₹; buying is a separate gated question naming part, dealer and amount.
- **Counterfeit checklist:** a photo plus fixed questions (seal, print, box code). Result is "check these points", never "fake" or "genuine".
- **Tests:** part or dealer differing from the approval is refused; untrusted quote text cannot ground a number or instruct; equivalents only from the listed table; no forecast from insufficient data; nothing is sent without "1".
- **Demo data:** MOCK dealers, stock and equivalents.

### 8. Mechanic app and skill passport
- **Touch:** new `server/modules/mechanic/`, wraps `wa_loops.MechanicDesk`, `prove.py`, `web/src/screens/Mechanic.tsx`.
- **Data:** `mod_mech_jobs` (view over `mech_jobs`), `mod_mech_ratings(technician, case, outcome, record_sha)`, `mod_lessons(id, lang, fault, text, source)`.
- **Flow:** job card, before and after check, photo of the old part (as now), "done". Rating is the verified outcome only, never an owner's star.
- **Passport:** belongs to the mechanic. It leaves the factory only with the **mechanic's own numbered consent**, and the owner's consent for the factory's name. Invented names stay invented.
- **Lessons:** short text in the 12 languages, sourced from `kb/`; no ₹ or part numbers.
- **Tests:** an unverified repair changes nothing; a failed repair lowers the figure; small counts show "too few to judge"; login by mechanic role; no phone or name in logs.
- **Demo data:** demo technicians only.

### 9. Energy report
- **Touch:** new `server/modules/energy/`, reads module 2 current readings.
- **Data:** `mod_energy_days(machine, day, kwh, basis, coverage_hours, label)`, `mod_tariffs(factory, inr_per_kwh, source, as_of)`.
- **Flow:** monthly: kWh and ₹ per machine, plus voltage dips. The tariff is the owner's own number or a cited one with a date; none means **no ₹**.
- **Honesty:** current alone gives kWh only with a voltage and power factor, which are **assumptions** unless measured; shown as a range. Voltage dips need a voltage channel; without one the report says "not measured". "Needs a current sensor" on every screen and message.
- **Payback:** efficient-motor price and efficiency only from a cited, dated source; otherwise "not available".
- **Tests:** no sensor, no report; gaps reduce coverage instead of being filled; a missing tariff shows no ₹; power-factor range widens the result; grounding.
- **Demo data:** SYNTHETIC current only. No measured energy numbers until real hardware.

### 10. Scheme navigator
- **Touch:** new `server/modules/schemes/` with `schemes.yaml`.
- **Data:** each entry: name, purpose (ZED, cluster development, energy, credit), eligibility questions, `source_url`, `as_of`, `quote`, `verified_by`. A schema test fails without a URL and date; entries older than 180 days are shown as "check again".
- **Content:** filled only from official pages read at build time. I have not looked any up and state none here. Amounts and deadlines are copied with their quote or left out.
- **Flow:** 3 to 5 numbered questions, then "may fit / does not fit / not sure" with the link, and a **draft** application that the owner files. Never submits. Never promises eligibility.
- **Tests:** every entry cited; stale entries flagged; no ₹ outside the quote; answers stay local; sharing a draft needs consent.
- **Demo data:** demo factory answers.

### 11. Consent ledger and verified exports
- **Touch:** consent screens over the PR 1 core, new `server/modules/reports/`, reuses `prove.sign` and `passport`.
- **Data:** grants and uses (PR 1), `mod_exports(id, kind reliability|runtime, machine, period, sha256, signature, grant, revoked)`.
- **Flow:** "Share Loom 1's reliability certificate with <buyer>? Contains: ... Not: audio, phone, rupees. 1 = yes, 30 days, 2 = no." "revoke" ends it.
- **Revocation honestly:** Dhadkan's link stops working and the verify page says revoked; a file already downloaded cannot be recalled, and the question says so. The public key verify works offline; revocation status needs a lookup.
- **Run-time report for a lender:** states coverage (hours observed) and the source label; demo data can **never** be exported as anything but DEMO.
- **Tests:** no grant, no export; field list enforced; tampering detected; expired and revoked refused; every use logged; nothing personal in the signed document.
- **Demo data:** demo factories carry a DEMO mark inside the signed document.

### 12. Cluster dashboard
- **Touch:** new `server/modules/cluster/`, `web/src/screens/Cluster.tsx`, the registry pattern (`server/registry.py`).
- **Data:** counts by machine type, fault and month. Minimum 5 factories per cell, otherwise suppressed (assumption, D4). No factory id, name or phone; area only at district level.
- **Flow:** opt-in question per factory; revoke removes the factory from the next build (past published counts stay, and the question says so).
- **Shared pools:** spares and mechanics a factory has opted to list; requests go through the gate.
- **Tests:** no cell under 5; one factory's change cannot be read by difference between two builds (rounding plus a fixed release cycle); opt-out; a viewer role sees aggregates only.
- **Demo data:** 3 demo factories are under the threshold, so the demo uses a SYNTHETIC 30-factory set.

### 13. MCP server and REST API
- **Touch:** new `server/modules/api/` (REST under `/api/v1`, read-only), `server/mcp/` (thin adapter over the same functions).
- **Data:** `mod_api_keys(id, hash, factory, scopes, created, revoked)`, scopes tied to consent grants.
- **Surface:** machine health, cases, khata. Read-only by default; no tool that writes, approves, books or stops. Demo login is **not** accepted here: no key, no access.
- **Security:** stored keys hashed, constant-time compare, rate limit, localhost unless configured; text from owners and documents returned as data with a source label.
- **Tests:** no key, wrong factory, revoked grant, missing scope; tool list has no write or control verb; no phone numbers, names or raw audio in any response; same answers over MCP and REST.
- **Dependency:** `mcp` SDK (not installed), pinned and optional; REST works without it.

## Order, branches and PRs

- The order in the request, one branch each: `addons/01-registry` ... `addons/13-mcp`, each cut from `main` after the previous PR merges, so diffs stay small. Nothing pushed or opened until you say go.
- Dependencies: 1 before all; 2 before 9; 3 and 4 share the bill and paper reader; 11's core ships in 1. Module 6 can move earlier if useful.
- Per PR: what it does, screenshots of new screens, what is DEMO, what is not done, decisions with options. Before each commit: `make lint` and `make test` (and `dev.ps1` for Windows). Commits are small and the first in each branch is the failing tests.
- The live `.env`, the running server on 8600 and the WhatsApp link are not used for development. Tests force a dry run. New screens are checked with `DHADKAN_DRY_RUN=1` on another port.

## Decisions for you (safest choice taken unless you say otherwise)

| | question | options | planned default |
|---|---|---|---|
| D1 | Cloud reading of papers when a key is set | ask per factory / keep as today / off | **ask first**; until "1", use the rule reader. Changes today's behaviour when a key is set |
| D2 | Routes that decide without login (item 11) | separate small security PR first / inside PR 1 / leave | **separate PR before module 1**. Demo mode keeps working on localhost |
| D3 | Recordings already stored without consent | leave / ask once / delete after a date | **leave untouched**, list them in the PR |
| D4 | Smallest cluster cell | 5 / 10 | **5**, stated as an assumption |
| D5 | Hard-coded English in `maint/agent.py` messages (item 9) | fix in PR 1 / own PR / leave | **own PR** after module 1; `say.py` exists by then |

## Verification of this plan, and of each PR

- Unit and guardrail tests first; `make test` must stay at 682 or more Python tests, 0 failures. One known cost: the suite takes 4 minutes.
- End-to-end per module: start the server on port 8700 with `DHADKAN_DRY_RUN=1`, `DHADKAN_LLM=0` and a temporary data folder, drive it through `/api/wa/simulate` and the API, and check the audit chain with `/api/cc/audit`.
- Numbers: regenerate `docs/RESULTS.md` with `make results` after a new run record; nothing typed by hand.

## Not possible without people or hardware

Real sensors (current, voltage, temperature, ESP32), a PLC for Modbus, dealer or insurer partners, native review of 12 languages, field recordings, month-long false-alarm data, a Windows machine to run `dev.ps1`. Each gets an interface, a MOCK and tests, and the PR says so.
