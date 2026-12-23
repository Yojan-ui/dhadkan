# Dhadkan as a website on Render

Two ways, both from GitHub with no computer of yours left running:

- **The whole app** (`render.yaml`, free): dashboard, 3D, Demo mode with WhatsApp to any number, the phone
  recorder, the repair agent, and the built-in WhatsApp link from your own number. You drive it with your owner
  code; everyone else only watches. Free means it sleeps after 15 idle minutes and forgets on waking (below);
  $7.25 a month keeps it awake with a disk.
- **The free public demo** (`deploy/render-public.yaml`, $0): read-only, resets every 15 minutes, no WhatsApp.

## The whole app on Render (once, about 30 minutes)

1. Open <https://dashboard.render.com/blueprints>, sign in with GitHub, click **New Blueprint Instance** and
   pick the `dhadkan` repository. Render reads `render.yaml`: one free web service, `dhadkan`.
2. Render asks for three values:
   - `DHADKAN_OWNER_CODE`: a code you choose (letters and digits). You type it once per phone or laptop.
   - `PUBLIC_BASE_URL`: leave it empty for now (step 4).
   - `DHADKAN_DEMO_TO`: optional, the +91 number Demo mode sends to first.
3. Click **Apply**. No card is needed on the free plan. The first build takes 10 to 20 minutes.
4. Copy the address at the top of the service page (`https://dhadkan-xxxx.onrender.com`), put it in
   **Environment** as `PUBLIC_BASE_URL` and save (Render redeploys by itself).
5. **Link WhatsApp.** On the laptop open `https://dhadkan-xxxx.onrender.com/whatsapp/link`, type your owner code,
   and scan the QR with your phone: WhatsApp, Settings, Linked devices, Link a device. The page then says
   "Linked as +91...".
6. Open the address on the phone, press any owner button, type the code: that browser is the owner for 12 hours.

**WhatsApp stays linked.** Scan the QR once. The login is saved, encrypted (`WA_AUTH_KEY`, made by Render), in
a free Supabase table, and put back each time the service starts, so it is linked again after a sleep or a deploy
with no new QR (`tools/wa-web/store.mjs`). Logged out from the phone? `/whatsapp/link` shows a fresh QR.

**What free still costs you.** After 15 minutes with no visitor the service sleeps; the next visit wakes it in
about a minute, and WhatsApp reconnects by itself (an alert pressed meanwhile waits in the queue and goes out
when it is up). Alerts history and phone checks start fresh after each sleep. While asleep it sends nothing.
To keep it awake all day for free: a free monitor (for example cron-job.org or UptimeRobot) that opens
`https://dhadkan-xxxx.onrender.com/api/meta` every 10 minutes; one always-on service fits in Render's free 750
hours a month. To keep data as well: in the service's Settings pick **Starter** ($7), add a 1 GB disk at
`/var/data` and the variable `DHADKAN_STATE_DIR=/var/data`.

The Supabase project (`dhadkan`, Mumbai, free) holds only the encrypted login: table `wa_auth`, readable by
nobody directly; `wa_auth_get` / `wa_auth_put` accept only the `WA_STORE_TOKEN` that used them first. A free
Supabase project pauses after a week with no use; restore it from supabase.com if WhatsApp asks for a QR again.
If you ever recreate the Render service (new token), clear the old owner first in Supabase's SQL editor:
`delete from wa_auth_owner; delete from wa_auth;`

Every merge to `main` deploys again by itself.
Other keys from your Mac's `.env` (Twilio, Lyzr, Anthropic, Sarvam, more phone numbers) go in the service's
**Environment** page, one per line, never in git.

**Memory.** App plus WhatsApp link measured about 250 MB in Docker, inside the 512 MB of Free and Starter. If
the service restarts with "out of memory", change the instance to Standard ($25, 2 GB) in Settings.

**Not on Render:** Granite (a CPU server takes minutes per decision; the rules plan runs, the same fallback as
on the Mac without Ollama) and the speech models for voice notes and voice replies (need the 4 GB, $85 plan).
For those, keep the Mac (below) or use your own server (docs/SERVER.md, `deploy/dhadkan.sh voice`).
`render.yaml` sets `DHADKAN_STT_WHISPER=0`, so a recording never loads a model that does not fit: the site's microphone
uses the browser, and a WhatsApp voice note is answered with "please type". On a 4 GB plan set it to `1`.

The WhatsApp link is unofficial (a linked device, like WhatsApp Web): WhatsApp can ban a number that sends
automated messages. It keeps a 3 s gap and at most 30 messages an hour. Only one copy may run per number, so
stop `make wa-web` on the Mac while Render is linked.

### The free public demo: what runs where

| Piece | Public demo (free) | Your own computer |
|---|---|---|
| Dashboard, 3D, Demo mode, agent (fixed rules plan) | yes | yes |
| Phone check (Record with phone: learn 3, then a verdict and why) | yes, a phone alone: open the site, tap **Record** | through a tunnel |
| WhatsApp verdict of a phone check | no: the verdict shows on screen | yes |
| Granite planner (Ollama) | no: rules plan runs instead (`DHADKAN_LLM=0`) | yes |
| WhatsApp link (`tools/wa-web`) | no | yes |
| Voice replies / voice notes (large speech models) | no: upload answers 503 | yes |

Visitors come through Render's proxy, so `server/auth.py` makes every one of them a **viewer**: they look around,
and approving, booking, paying or replying as the owner is refused. The demo restarts itself every
`DHADKAN_PUBLIC_RESET_MIN` minutes (default 15) so one visitor never leaves it broken for the next
(`server/public.py`). The only value to add is your owner code (below); do not add other `.env` values to it.

A visitor never gets a phone number, on this site or through a tunnel to your own computer: before any answer leaves,
`server/private.py` shortens every number in it to its last 3 digits, also inside free text such as an old WhatsApp
reply. Only the owner and the technician see whole numbers. Anyone who knows the owner code counts as the owner.

## Exactly the laptop, on your phone (Mac at home)

No Mac left running: put the whole app (WhatsApp link included) on a rented server instead, see
[SERVER.md](SERVER.md).

The public site cannot run Granite, the WhatsApp link or the voice models (too big for it). For all of them on
the phone, leave Dhadkan running on your own computer and open it from the phone through the tunnel:

1. In `.env` on the computer set `DHADKAN_OWNER_CODE=<a code you choose>` and `NGROK_AUTHTOKEN` (already set on
   the Mac). Start Dhadkan as usual (`make demo-ims`, Windows `.\dev.ps1 demo-ims`) and the WhatsApp link
   (`make wa-web`) if you want alerts sent.
2. Open the ngrok address on the phone (the "Record with phone" panel on the laptop shows it as a QR code).
3. Press any owner button; type your code once. That phone is now the owner for 12 hours: same screens, same
   Granite plans, same WhatsApp and voice as the laptop. Anyone else with the link can only watch.

## Drive everything from your phone (owner code)

Visitors only watch. To press every button yourself (Demo mode, Haan / Nahi, Operator, curveballs), set your own
code as `DHADKAN_PUBLIC_OWNER_KEY`: Render asks for it when you click **Apply** (later: the service's
**Environment** page). On the phone, press any owner button; the site asks "Enter your Dhadkan code" once, and
that browser is the owner of the SIMULATED demo for 12 hours. Everyone else stays a viewer. The code works only
on the public site (`DHADKAN_PUBLIC=1`); it is not one of the factory tokens.

## Check a machine with only a phone

Open the site on the phone, tap **Record**, pick a machine slot, put the phone on the machine and tap
**Check (10 seconds)**. The first 3 checks learn that sound's normal; every check after that says normal or off,
and why. Anything with a steady sound works (a car engine at idle too), but the fault classifier only learned
fans, pumps, valves and slide rails, so for other machines go by "what changed", not the fault guess. Checks live
on the site's own disk: a free site that has slept starts the slot's learning again.

## Put the free public demo online (once, about 10 minutes)

1. Open <https://dashboard.render.com/blueprints>, sign in with GitHub, and click **New Blueprint Instance**.
2. Pick the `dhadkan` repository and set **Blueprint Path** to `deploy/render-public.yaml`. Render shows one
   web service, `dhadkan-demo`.
3. Click **Apply**. The first build takes 10 to 15 minutes (TensorFlow, the web app, the 198 MB of demo clips).
4. The site is at `https://dhadkan-demo-xxxx.onrender.com`. Every merge to `main` deploys again by itself.

**Free vs paid.** The free plan sleeps after 15 minutes without visitors; the next visitor waits about a
minute while it wakes. For judging days switch the service to **Starter** ($7 a month) in its Settings, and
back to Free afterwards.

**Own name (optional).** Buy a domain (a `.in` is a few hundred rupees a year), then in the service's
Settings, Custom Domains, add it and copy the DNS record Render shows into your domain seller's page.

## Run the same container yourself

```
docker build -t dhadkan .                     # --build-arg DEMO_DATA=0 skips the 198 MB of clips
docker run -p 8600:8600 dhadkan               # then open http://127.0.0.1:8600
```

Without the clips the site still runs; the machines other than Loom 4 then show "no readings".

The build also scores every clip once (`python -m server.clip_scores`), so a small host replays them without running
the sound models again. On a tenth of a processor, like the free plan's, Demo mode then reaches its alert in
under two minutes (measured on a test machine held to that, one page open); before, the first 15 readings took minutes.
