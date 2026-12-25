# Multi-stage Dockerfile for HK ChronoBuild (Node 22 builder -> Nginx Alpine)
# Ensure web/public/data/ is generated via the Python pipeline before building.

FROM node:22-alpine AS builder
WORKDIR /app/web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/nginx-main.conf /etc/nginx/nginx.conf
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY deploy/auth-disabled.inc /etc/nginx/auth.inc
COPY --from=builder /app/web/dist /var/www/hk-chronobuild
# Pre-compress static text/JSON/GeoJSON/JS/CSS assets at level 9 so Nginx serves .gz via sendfile with zero CPU.
# Intentionally excludes .pmtiles (internally compressed and accessed via HTTP Range requests).
RUN find /var/www/hk-chronobuild -type f \
      \( -name '*.js' -o -name '*.css' -o -name '*.json' -o -name '*.geojson' -o -name '*.svg' -o -name '*.html' \) \
      -size +1024c \
      -exec gzip -9 -k {} +
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
