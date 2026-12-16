#!/usr/bin/env bash
# Dhadkan on your own Linux server (docs/SERVER.md). Run as root on a fresh Ubuntu server:
#
#   curl -fsSL https://raw.githubusercontent.com/Yojan-ui/dhadkan/main/deploy/dhadkan.sh | bash -s install
#
# then, from /opt/dhadkan:  deploy/dhadkan.sh qr | update | logs | status | granite | voice | stop
set -euo pipefail

REPO_URL="${DHADKAN_REPO:-https://github.com/Yojan-ui/dhadkan.git}"
DIR="${DHADKAN_DIR:-/opt/dhadkan}"
dc() { docker compose -f "$DIR/deploy/compose.yaml" --env-file "$DIR/.env" "$@"; }
say() { printf '\n== %s\n' "$*"; }
setenv() {  # setenv KEY VALUE: set KEY in .env (added if missing), keeping every other line
  if grep -q "^$1=" "$DIR/.env"; then sed -i "s|^$1=.*|$1=$2|" "$DIR/.env"; else echo "$1=$2" >> "$DIR/.env"; fi
}
getenv() { grep "^$1=" "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2- || true; }

install() {
  [ "$(id -u)" = 0 ] || { echo "run as root (sudo -i first)"; exit 1; }
  say "Docker and git"
  command -v git >/dev/null || { apt-get update -q && apt-get install -y -q git curl; }
  command -v docker >/dev/null || curl -fsSL https://get.docker.com | sh
  [ -d "$DIR/.git" ] || git clone -q "$REPO_URL" "$DIR"
  cd "$DIR"

  say "Settings (.env, kept on this server only)"
  [ -f .env ] || cp .env.example .env
  chmod 600 .env
  local ip domain code
  ip="$(curl -fsS4 https://api.ipify.org || hostname -I | awk '{print $1}')"
  domain="$(getenv DHADKAN_DOMAIN)"
  [ -n "$domain" ] || domain="${ip//./-}.sslip.io"   # a free name that points at this server's IP
  setenv DHADKAN_DOMAIN "$domain"
  setenv PUBLIC_BASE_URL "https://$domain"
  [ -n "$(getenv DHADKAN_OWNER_CODE)" ] || setenv DHADKAN_OWNER_CODE "$(openssl rand -hex 4)"
  [ -n "$(getenv DHADKAN_SESSION_SECRET)" ] || setenv DHADKAN_SESSION_SECRET "$(openssl rand -hex 32)"
  [ -n "$(getenv WA_WEB_TOKEN)" ] || setenv WA_WEB_TOKEN "$(openssl rand -hex 16)"
  [ -n "$(getenv WHATSAPP_PROVIDER)" ] || setenv WHATSAPP_PROVIDER web
  [ -n "$(getenv WA_WEB_URL)" ] || setenv WA_WEB_URL http://127.0.0.1:8650
  [ -n "$(getenv DHADKAN_LLM)" ] || setenv DHADKAN_LLM 0
  code="$(getenv DHADKAN_OWNER_CODE)"

  say "Building and starting (the first build takes 10 to 20 minutes)"
  dc up -d --build
  say "Dhadkan is starting at https://$domain"
  echo "Your owner code: $code  (type it once on your phone or laptop when the site asks; everyone else only watches)"
  echo "Next: link WhatsApp with   $DIR/deploy/dhadkan.sh qr"
}

qr() {  # the WhatsApp QR: scan it in WhatsApp > Settings > Linked devices > Link a device
  echo "The same QR is on https://$(getenv DHADKAN_DOMAIN)/whatsapp/link (after your owner code)."
  echo "Waiting for the QR (Ctrl-C when WhatsApp says linked; the link keeps running)"
  dc logs -f --tail 60 dhadkan
}

update() {  # the latest main from GitHub, rebuilt; data, WhatsApp login and certificates are kept
  cd "$DIR" && git pull -q --ff-only && dc up -d --build && dc ps
}

granite() {  # Granite on this server (Ollama): needs about 16 GB RAM, and is slow without a GPU
  dc --profile granite up -d ollama
  local model; model="$(getenv DHADKAN_MODEL)"
  dc exec ollama ollama pull "${model:-ibm/granite4.2:8b-q3_K_M}"
  dc exec ollama ollama pull granite-embedding
  setenv DHADKAN_LLM 1
  dc --profile granite up -d
  echo "Granite is on. Off again: set DHADKAN_LLM=0 in $DIR/.env and run deploy/dhadkan.sh update"
}

voice() {  # voice notes and voice replies: needs about 4 GB RAM and HF_TOKEN in .env (docs/VOICE_NOTES.md)
  [ -n "$(getenv HF_TOKEN)" ] || { echo "put your Hugging Face token in $DIR/.env as HF_TOKEN first"; exit 1; }
  setenv DHADKAN_BUILD_VOICE 1
  dc up -d --build
  dc exec dhadkan python -m scripts.fetch_voice_models
  dc restart dhadkan
}

case "${1:-help}" in
  install) install ;;
  qr) qr ;;
  update) update ;;
  logs) dc logs -f --tail 100 ;;
  status) dc ps; echo; echo "https://$(getenv DHADKAN_DOMAIN)" ;;
  granite) granite ;;
  voice) voice ;;
  stop) dc down ;;
  *) echo "usage: deploy/dhadkan.sh install | qr | update | logs | status | granite | voice | stop" ;;
esac
