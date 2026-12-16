"""Link WhatsApp from the website: the QR of tools/wa-web on a page, for a server with no terminal to show it in.

GET /whatsapp/link        the page (owner code form, then the QR, then "linked as +91...")
GET /api/wa-web/link      owner only: {"running", "ready", "me", "svg"}

Owner only, because whoever scans the QR makes their own number the one every alert goes out from.
The page draws nothing itself until the owner has typed the code (POST /api/cc/login, server/auth.py).
"""

from typing import Any

import httpx
import segno
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from . import auth
from .notify import env
from .notify.whatsapp import WA_WEB_URL


def status(client: httpx.Client | None = None) -> dict[str, Any]:
    """What tools/wa-web says now, with the QR drawn as SVG while WhatsApp waits for a scan."""
    if (env.get("WHATSAPP_PROVIDER") or "").lower() != "web":
        return {"running": False, "ready": False, "me": None, "svg": None,
                "hint": "WHATSAPP_PROVIDER is not web: the built-in WhatsApp link is off"}  # fmt: skip
    url = (env.get("WA_WEB_URL") or WA_WEB_URL).rstrip("/")
    token = env.get("WA_WEB_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    http = client or httpx.Client(timeout=2.0)
    try:
        qr = http.get(f"{url}/qr", headers=headers).json()
        me = http.get(f"{url}/status", headers=headers).json().get("me")
    except (httpx.HTTPError, ValueError):
        return {"running": False, "ready": False, "me": None, "svg": None,
                "hint": "the WhatsApp link is starting (or not running); this page tries again by itself"}  # fmt: skip
    text = qr.get("qr")
    svg = segno.make(text, error="l").svg_inline(scale=6, border=2, light="#ffffff") if text else None
    hint = None if qr.get("ready") or svg else "waiting for WhatsApp to send a QR"
    return {"running": True, "ready": bool(qr.get("ready")), "me": me, "svg": svg, "hint": hint}


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dhadkan · Link WhatsApp</title>
<style>
 body{margin:0;font:16px/1.5 system-ui,sans-serif;background:#111418;color:#e8e8e8;display:flex;justify-content:center}
 main{max-width:440px;padding:32px 20px}
 h1{font-size:22px;margin:0 0 8px;color:#ff8a1f} p{margin:8px 0;color:#b8bcc4}
 input,button{font:inherit;padding:10px 12px;border-radius:8px;border:1px solid #333}
 input{background:#1b1f25;color:#eee;width:60%} button{background:#ff8a1f;color:#111;border:0;font-weight:600}
 #qr{background:#fff;border-radius:12px;padding:12px;display:inline-block;margin-top:12px}
 .ok{color:#4cd47a;font-weight:600} .err{color:#ff6b5a}
</style></head><body><main>
<h1>Link WhatsApp</h1>
<p>Dhadkan sends alerts from the number that scans this QR. Use your own phone.</p>
<form id="login" hidden><p>Type your owner code first.</p>
 <input id="code" type="password" autocomplete="current-password" placeholder="Owner code">
 <button>Open</button><p id="msg" class="err"></p></form>
<div id="out"></div>
<p>On your phone: WhatsApp, Settings, Linked devices, Link a device, then point it at the QR.
The QR changes every 20 seconds; this page follows it.</p>
<p><a href="/" style="color:#ff8a1f">Back to Dhadkan</a></p>
<script>
const out = document.getElementById("out"), form = document.getElementById("login");
async function tick() {
  const r = await fetch("/api/wa-web/link", {credentials: "same-origin"});
  if (r.status === 401 || r.status === 403) { form.hidden = false; out.innerHTML = ""; return; }
  form.hidden = true;
  const s = await r.json();
  if (s.ready) out.innerHTML = '<p class="ok">Linked as +' + (s.me || "") + '. Dhadkan can send now.</p>';
  else if (s.svg) out.innerHTML = '<div id="qr">' + s.svg + '</div>';
  else out.innerHTML = '<p>' + (s.hint || "waiting") + '</p>';
  setTimeout(tick, 3000);
}
form.onsubmit = async (e) => {
  e.preventDefault();
  const r = await fetch("/api/cc/login", {method: "POST", headers: {"Content-Type": "application/json"},
    credentials: "same-origin", body: JSON.stringify({token: document.getElementById("code").value})});
  if (r.ok) tick(); else document.getElementById("msg").textContent = "That code didn't work.";
};
tick();
</script></main></body></html>"""


def router() -> APIRouter:
    r = APIRouter()

    @r.get("/whatsapp/link", include_in_schema=False)
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE)

    @r.get("/api/wa-web/link", dependencies=[Depends(auth.owner)])
    def link() -> dict[str, Any]:
        return status()

    return r
