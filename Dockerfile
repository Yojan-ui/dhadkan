# Dhadkan as a public website (docs/HOSTING.md). One container: the FastAPI server serves the built web app.
# DEMO data only: Granite (Ollama), the WhatsApp link and the speech models stay on the owner's own computer.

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
COPY . .
COPY --from=web /app/web/dist ./web/dist
# The clips the dashboard replays (198 MB, DCASE 2020, CC BY 4.0). Build with --build-arg DEMO_DATA=0 to skip:
# the site still runs (Demo mode needs none), the other machines then show "no readings".
ARG DEMO_DATA=1
RUN if [ "$DEMO_DATA" = "1" ]; then python -m data.real demo || echo "demo clips not downloaded; continuing"; fi
RUN useradd --create-home dhadkan && chown -R dhadkan /app
USER dhadkan
EXPOSE 8600
CMD ["python", "-m", "server.demo", "--host", "0.0.0.0", "--ims", "--no-open", "--no-tunnel"]
