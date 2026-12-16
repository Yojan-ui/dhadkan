#!/bin/sh
# Brings the repo's own data files (data/sim, data/demo, ...) up to date when data/ is a volume that outlives
# the image (deploy/compose.yaml). Only files newer in the image are copied; databases and recordings stay.
if [ -d /app/data.dist ]; then
  cp -a -u /app/data.dist/. /app/data/ 2>/dev/null || true
fi
exec "$@"
