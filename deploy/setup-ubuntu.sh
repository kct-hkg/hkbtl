#!/usr/bin/env bash
set -euo pipefail

# HK ChronoBuild — Automated AWS EC2 Ubuntu (22.04 / 24.04) Setup Script
# Usage:
#   sudo bash deploy/setup-ubuntu.sh                  # Full setup including data pipeline
#   sudo bash deploy/setup-ubuntu.sh --skip-pipeline  # Skip pipeline if web/public/data/ exists

SKIP_PIPELINE=0
for arg in "$@"; do
  case "$arg" in
    --skip-pipeline) SKIP_PIPELINE=1 ;;
    *) echo "Unknown flag: $arg" >&2; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
WEB_ROOT="/var/www/hk-chronobuild"
SITE_AVAIL="/etc/nginx/sites-available/hk-chronobuild"
SITE_ENABLED="/etc/nginx/sites-enabled/hk-chronobuild"

echo "==> Installing system dependencies (nginx, curl, rsync, python3-venv)..."
apt-get update -qq
apt-get install -y -qq nginx curl rsync ca-certificates python3 python3-venv

# Install Node.js 22 if missing or older than v20
if ! command -v node >/dev/null 2>&1 || [ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 20 ]; then
  echo "==> Installing Node.js 22 LTS..."
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y -qq nodejs
fi

# Optionally run the Python open-data pipeline
if [ "${SKIP_PIPELINE}" -eq 0 ]; then
  echo "==> Setting up Python geospatial pipeline..."
  if [ ! -d "${REPO_DIR}/pipeline/.venv" ]; then
    python3 -m venv "${REPO_DIR}/pipeline/.venv"
  fi
  "${REPO_DIR}/pipeline/.venv/bin/pip" install --upgrade pip -q
  "${REPO_DIR}/pipeline/.venv/bin/pip" install -e "${REPO_DIR}/pipeline" -q
  echo "==> Running open-data pipeline (BD CSV + LandsD WFS)..."
  (cd "${REPO_DIR}" && "${REPO_DIR}/pipeline/.venv/bin/python" -m pipeline.run --stage all --footprints-region harbour)
else
  echo "==> Skipping pipeline (--skip-pipeline)."
  if [ ! -f "${REPO_DIR}/web/public/data/buildings-points.geojson" ]; then
    echo "ERROR: ${REPO_DIR}/web/public/data/buildings-points.geojson not found." >&2
    exit 1
  fi
fi

# Build frontend
echo "==> Building frontend production bundle..."
(cd "${REPO_DIR}/web" && npm ci --no-audit --no-fund && npm run build)

# Sync built static site to Nginx web root
echo "==> Deploying static files to ${WEB_ROOT}..."
mkdir -p "${WEB_ROOT}"
rsync -a --delete "${REPO_DIR}/web/dist/" "${WEB_ROOT}/"
chown -R www-data:www-data "${WEB_ROOT}"

# Configure Nginx
echo "==> Configuring Nginx site..."
cp "${REPO_DIR}/deploy/nginx.conf" "${SITE_AVAIL}"
ln -sf "${SITE_AVAIL}" "${SITE_ENABLED}"
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl enable nginx
systemctl reload nginx

echo ""
echo "✅ HK ChronoBuild is live on port 80!"
echo "   Next step (optional HTTPS): sudo apt-get install -y certbot python3-certbot-nginx && sudo certbot --nginx -d your-domain.com"
