# Dhadkan as a public website

A permanent https link anyone can open on a phone or laptop, with no computer of yours left running. It shows
the **demo**: the real NASA IMS bearing failure playing as Loom 4, the agent's plan, the 3D floor, the phone
recorder. Everything on it is demo data, labelled as such.

## What runs where

| Piece | Public site (Render) | Your own computer |
|---|---|---|
| Dashboard, 3D, Demo mode, agent (fixed rules plan) | yes | yes |
| Phone recorder (`/record`, needs https) | yes | through a tunnel |
| Granite planner (Ollama) | no: rules plan runs instead (`DHADKAN_LLM=0`) | yes |
| WhatsApp link (`tools/wa-web`) | no | yes |
| Voice replies / voice notes (large speech models) | no: upload answers 503 | yes |

Visitors come through Render's proxy, so `server/auth.py` makes every one of them a **viewer**: they look around,
and approving, booking, paying or replying as the owner is refused. The demo restarts itself every
`DHADKAN_PUBLIC_RESET_MIN` minutes (default 15) so one visitor never leaves it broken for the next
(`server/public.py`). No secret is needed on the public site; do not add `.env` values to it.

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
