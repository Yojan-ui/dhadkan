# The built-in WhatsApp link (tools/wa-web) for deploy/compose.yaml. Its login lives in a volume (scan once).
FROM node:22-slim
WORKDIR /app/tools/wa-web
COPY tools/wa-web/package.json tools/wa-web/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY tools/wa-web/index.mjs ./
CMD ["node", "index.mjs"]
