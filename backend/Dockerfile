FROM node:20-alpine AS base
WORKDIR /app

RUN apk add --no-cache \
    chromium nss freetype freetype-dev harfbuzz \
    ca-certificates ttf-freefont curl

ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
ENV CHROMIUM_PATH=/usr/bin/chromium-browser
ENV NODE_ENV=production

# ── Dependencies ──────────────────────────────────────────
FROM base AS deps
COPY package*.json ./
RUN npm install

# ── Production image ──────────────────────────────────────
FROM deps AS production
COPY src ./src
RUN mkdir -p logs uploads

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -f http://localhost:3001/api/health || exit 1

EXPOSE 3001
CMD ["node", "src/index.js"]
