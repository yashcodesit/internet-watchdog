FROM node:24-bookworm-slim AS build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts frontend/prerender.mjs ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /frontend/dist /srv
COPY deploy/Caddyfile /etc/caddy/Caddyfile
