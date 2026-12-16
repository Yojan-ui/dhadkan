# Dhadkan as a public website

A permanent https link anyone can open on a phone or laptop, with no computer of yours left running. It shows
the **demo**: the real NASA IMS bearing failure playing as Loom 4, the agent's plan, the 3D floor, the phone
recorder. Everything on it is demo data, labelled as such.

## What runs where

| Piece | Public site (Render) | Your own computer |
|---|---|---|
| Dashboard, 3D, Demo mode, agent (fixed rules plan) | yes | yes |
| Phone check (Record with phone: learn 3, then a verdict and why) | yes, a phone alone: open the site, tap **Record with phone** | through a tunnel |
| WhatsApp verdict of a phone check | no: the verdict shows on screen | yes |
| Granite planner (Ollama) | no: rules plan runs instead (`DHADKAN_LLM=0`) | yes |
| WhatsApp link (`tools/wa-web`) | no | yes |
| Voice replies / voice notes (large speech models) | no: upload answers 503 | yes |

Visitors come through Render's proxy, so `server/auth.py` makes every one of them a **viewer**: they look around,
and approving, booking, paying or replying as the owner is refused. The demo restarts itself every
`DHADKAN_PUBLIC_RESET_MIN` minutes (default 15) so one visitor never leaves it broken for the next
(`server/public.py`). The only value to add is your owner code (below); do not add other `.env` values to it.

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

Open the site on the phone, tap **Record with phone**, pick a machine slot, put the phone on the machine and tap
**Check (10 seconds)**. The first 3 checks learn that sound's normal; every check after that says normal or off,
and why. Anything with a steady sound works (a car engine at idle too), but the fault classifier only learned
fans, pumps, valves and slide rails, so for other machines go by "what changed", not the fault guess. Checks live
on the site's own disk: a free site that has slept starts the slot's learning again.

## Put it online (once, about 10 minutes)

1. Open <https://dashboard.render.com/blueprints>, sign in with GitHub, and click **New Blueprint Instance**.
2. Pick the `dhadkan` repository. Render reads `render.yaml` and shows one web service, `dhadkan`.
3. Click **Apply**. The first build takes 10 to 15 minutes (TensorFlow, the web app, the 198 MB of demo clips).
4. The site is at `https://dhadkan.onrender.com` (or `dhadkan-xxxx.onrender.com` if the name is taken).
   Every merge to `main` deploys again by itself.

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
