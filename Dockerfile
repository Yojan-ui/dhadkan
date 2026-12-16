# Dhadkan as a public website (docs/HOSTING.md). One container: the FastAPI server serves the built web app.
# On Render: DEMO data only (Granite, the WhatsApp link and the speech models stay off). The full app on your own
# server (the same image, with the WhatsApp link and https beside it): deploy/compose.yaml, docs/SERVER.md.

FROM node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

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
RUN cp -a data /app/data.dist
COPY --from=web /app/web/dist ./web/dist
# The clips the dashboard replays (198 MB, DCASE 2020, CC BY 4.0). Build with --build-arg DEMO_DATA=0 to skip:
# the site still runs (Demo mode needs none), the other machines then show "no readings".
ARG DEMO_DATA=1
RUN if [ "$DEMO_DATA" = "1" ]; then python -m data.real demo || echo "demo clips not downloaded; continuing"; fi
RUN useradd --create-home dhadkan && mkdir -p /app/keys /home/dhadkan/.cache \
    && chown -R dhadkan /app /home/dhadkan
USER dhadkan
EXPOSE 8600
ENTRYPOINT ["sh", "/app/deploy/entrypoint.sh"]
CMD ["python", "-m", "server.demo", "--host", "0.0.0.0", "--ims", "--no-open", "--no-tunnel"]
