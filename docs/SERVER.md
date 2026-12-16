# The whole of Dhadkan on your own server

Render (docs/HOSTING.md) is the easiest way to put the whole app online. This page is the other way: a rented
Linux server, which can also run the voice models and Granite. It puts the **whole app** on that server, so it runs with your Mac switched off: the dashboard, 3D, Demo mode with WhatsApp sent to any
number, the phone recorder, the repair agent, and the built-in WhatsApp link from your own number. It is the
Mac + ngrok setup, moved to a server that never sleeps.

## What runs where

| Piece | Your server (2 GB) | + `voice` (4 GB) | + `granite` (16 GB) |
|---|---|---|---|
| Dashboard, 3D, Demo mode, repair agent (rules plan), phone recorder over https | yes | yes | yes |
| WhatsApp link from your own number (`tools/wa-web`), replies "1" / "2" / "3" | yes | yes | yes |
| Voice notes on alerts, owners' voice replies (needs `HF_TOKEN`) | no, text only | yes, slow on CPU | yes |
| Granite planner (Ollama) | no, rules plan | no | yes, but slow without a GPU |

Measured in Docker: the app with the WhatsApp link about 250 to 300 MB, Caddy (https) about 15 MB.
Granite on a CPU server answers in minutes, not the ~36 s of the Mac, so for a live Granite demo keep using the
Mac. The rules plan the server runs is the same fallback the Mac uses when Ollama is off.

## Put it online (once, about 30 minutes)

1. **Rent a server.** Any Ubuntu 24.04 server with 2 GB RAM works. Near India: DigitalOcean, Bangalore region,
   Basic droplet, 2 GB ($12 a month; 4 GB for voice notes). Pick "SSH key" or "Password" when it asks.
2. **Log in and run one line.** On the Mac: `ssh root@<server IP>`, then:

   ```
   curl -fsSL https://raw.githubusercontent.com/Yojan-ui/dhadkan/main/deploy/dhadkan.sh | bash -s install
   ```

   It installs Docker, puts Dhadkan in `/opt/dhadkan`, writes `/opt/dhadkan/.env` (your owner code, the
   WhatsApp link token, the address), builds and starts everything. The first build takes 10 to 20 minutes. At
   the end it prints the address (`https://<IP with dashes>.sslip.io`) and **your owner code**.
3. **Link WhatsApp.** Open `https://<address>/whatsapp/link` on the laptop and type the owner code, or run
   `/opt/dhadkan/deploy/dhadkan.sh qr` for the same QR in the terminal. On your phone open
   WhatsApp, Settings, Linked devices, Link a device, and scan it. Ctrl-C once it says linked. The login is kept
   across restarts and updates. This is the same unofficial link as on the Mac: WhatsApp can ban a number that
   sends automated messages, so keep using it for the demo only.
4. **Open the address** on your phone or laptop and press any owner button: type the owner code once. That
   browser is the owner for 12 hours; anyone else with the link only watches.

Your other keys (Twilio, Anthropic, Lyzr, Sarvam, phone numbers) go in `/opt/dhadkan/.env`, as on the Mac
(`nano /opt/dhadkan/.env`, then `deploy/dhadkan.sh update`). The file never leaves the server.

## Day to day

```
cd /opt/dhadkan
deploy/dhadkan.sh update     # latest main from GitHub, rebuilt; data, WhatsApp login, certificates kept
deploy/dhadkan.sh status     # what is running, and the address
deploy/dhadkan.sh logs       # live logs (Ctrl-C to leave)
deploy/dhadkan.sh voice      # voice notes + voice replies (HF_TOKEN in .env first; 4 GB server)
deploy/dhadkan.sh granite    # Granite on the server (16 GB server; slow on CPU)
deploy/dhadkan.sh stop       # stop everything (start again: update)
```

**Own name (optional).** Point a domain's A record at the server IP, set `DHADKAN_DOMAIN=yourname.in` and
`PUBLIC_BASE_URL=https://yourname.in` in `.env`, then `deploy/dhadkan.sh update`. Caddy gets the certificate.

## How it fits together

`deploy/compose.yaml` runs two containers: `dhadkan` (the same image as on Render, with the WhatsApp link
inside it on `127.0.0.1`, exactly as on the Mac) and `caddy` (https on ports 80 and 443). Every visitor arrives through Caddy, so `server/auth.py` treats them as viewers until they type
`DHADKAN_OWNER_CODE`. Databases, alerts, phone checks and the demo clips live in Docker volumes that survive
updates; `deploy/entrypoint.sh` refreshes only the repo's own files in `data/` from a new image.
