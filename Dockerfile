# Dhadkan in one container: the FastAPI server serves the built web app, and the built-in WhatsApp link
# (tools/wa-web) can run beside it (DHADKAN_WA_WEB_INSIDE=1). Used three ways:
#   render.yaml                 the whole app on Render, with a disk (docs/HOSTING.md)
#   deploy/render-public.yaml   the free read-only public demo on Render (DHADKAN_PUBLIC=1)
#   deploy/compose.yaml         the whole app on your own server (docs/SERVER.md)

FROM node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM node:22-slim AS wa
WORKDIR /app/tools/wa-web
COPY tools/wa-web/package.json tools/wa-web/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONIOENCODING=utf-8 \
    DHADKAN_PUBLIC=1 DHADKAN_LLM=0 PORT=8600
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
# VOICE=1 (deploy/compose.yaml, the full server): the speech models' libraries for voice notes and voice replies.
# The models themselves are fetched once on the server: deploy/dhadkan.sh voice (needs HF_TOKEN in .env).
ARG VOICE=0
COPY requirements-voice.txt ./
RUN if [ "$VOICE" = "1" ]; then apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r requirements-voice.txt; fi
COPY . .
# The repo's own data files, kept apart so a data/ volume can be brought up to date (deploy/entrypoint.sh)
RUN cp -a data /app/data.dist && rm -rf /app/data.dist/demo_clips
COPY --from=web /app/web/dist ./web/dist
COPY --from=wa /usr/local/bin/node /usr/local/bin/node
COPY --from=wa /app/tools/wa-web/node_modules ./tools/wa-web/node_modules
# The clips the dashboard replays ship in the repo (data/demo_clips, 56 MB, DCASE 2020 + MIMII DUE), so every
# machine has readings without Zenodo. DEMO_DATA=1 then tries to download more; a failed download never stops
# the build.
# Small hosts (Render free: 512 MB, 0.1 CPU): share one model per machine type, score each clip once.
ENV DHADKAN_LOW_MEM=1 MALLOC_ARENA_MAX=2 DHADKAN_KEEP_READINGS=1
ARG DEMO_DATA=1
RUN mkdir -p data/raw && cp -a data/demo_clips/. data/raw/ && rm -f data/raw/README.md \
    && if [ "$DEMO_DATA" = "1" ]; then python -m data.real demo || echo "demo clips not downloaded; continuing"; fi
# ... and score them now, on the build machine: the first 15 readings took such a host 5 minutes (server/clip_scores.py)
RUN python -m server.clip_scores || echo "clips not scored ahead; the server scores them as they play"; rm -f data/ingest.db*
RUN useradd --create-home dhadkan && mkdir -p /app/keys /app/tools/wa-web/auth /home/dhadkan/.cache \
    && chown -R dhadkan /app /home/dhadkan
# Starts as root only to hand a host's disk or volume to the dhadkan user; everything then runs as dhadkan
# (deploy/entrypoint.sh drops to it with setpriv).
EXPOSE 8600
ENTRYPOINT ["sh", "/app/deploy/entrypoint.sh"]
CMD ["python", "-m", "server.demo", "--host", "0.0.0.0", "--ims", "--no-open", "--no-tunnel"]
