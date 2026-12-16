#!/bin/sh
# Starts Dhadkan in its container (Dockerfile). As root it only prepares the writable folders, then everything
# runs as the dhadkan user.
#   DHADKAN_STATE_DIR=/var/data   a host's one persistent disk (Render): data/, keys/, the WhatsApp login and the
#                                 speech-model cache live there, so a redeploy keeps them
#   DHADKAN_WA_WEB_INSIDE=1       also run the built-in WhatsApp link (tools/wa-web) here, restarted if it stops
set -e
S="${DHADKAN_STATE_DIR:-}"
keep() {  # keep <folder in the image> <folder on the disk>: the disk copy wins from now on
  mkdir -p "$2"
  if [ ! -L "$1" ]; then
    [ -d "$1" ] && cp -a -u "$1/." "$2/"
    rm -rf "$1"
    ln -s "$2" "$1"
  fi
}
if [ -n "$S" ] && [ "$(id -u)" = 0 ]; then
  keep /app/data "$S/data"
  keep /app/keys "$S/keys"
  keep /app/tools/wa-web/auth "$S/wa-auth"
  keep /home/dhadkan/.cache "$S/cache"
fi
# the repo's own data files (data/sim, data/demo, ...) from this image; databases and recordings stay
if [ -d /app/data.dist ]; then cp -a -u /app/data.dist/. /app/data/ 2>/dev/null || true; fi

if [ "$(id -u)" = 0 ]; then
  for d in /app/data /app/keys /app/tools/wa-web/auth /home/dhadkan/.cache; do chown -R dhadkan:dhadkan "$d/" 2>/dev/null || true; done
  AS="setpriv --reuid=dhadkan --regid=dhadkan --init-groups"
else
  AS=""
fi

if [ "${DHADKAN_WA_WEB_INSIDE:-}" = "1" ]; then
  export DHADKAN_URL="http://127.0.0.1:${PORT:-8600}"
  (cd /app/tools/wa-web && while true; do $AS env HOME=/home/dhadkan NODE_OPTIONS=--max-old-space-size=160 node index.mjs || true; sleep 5; done) &
fi
exec $AS env HOME=/home/dhadkan "$@"
