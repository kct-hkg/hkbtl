#!/usr/bin/env bash
# Deploy HK ChronoBuild static assets to Amazon S3 + Amazon CloudFront.
#
# Features:
#   - Pre-compresses JS/CSS/JSON/GeoJSON/SVG/HTML with gzip -9 and sets Content-Encoding: gzip
#   - Uploads buildings-3d.pmtiles RAW (uncompressed) so HTTP 206 byte-Range requests work cleanly
#   - Sets immutable 1-year caching on /assets/*, 7-day caching on /data/details/*,
#     1-day caching on /data/*, and no-cache on /index.html (uploaded last)
#   - Invalidates CloudFront edge cache for updated entrypoints and manifests
#
# Usage:
#   ./deploy/deploy-s3-cloudfront.sh --env staging
#   ./deploy/deploy-s3-cloudfront.sh --env prod
#   # Or specify custom targets:
#   S3_BUCKET="my-bucket" CLOUDFRONT_DISTRIBUTION_ID="E123..." ./deploy/deploy-s3-cloudfront.sh
#
# Options:
#   --env <staging|prod>       Preset target (staging: hkbtl-staging-kcth-dev / EY69L59657MZY;
#                              prod: hkbtl-kcth-dev / E3BFG7O273ATM0)
#   --bucket <name>            Target S3 bucket (overrides $S3_BUCKET / --env)
#   --distribution-id <id>     CloudFront distribution ID (overrides $CLOUDFRONT_DISTRIBUTION_ID / --env)
#   --profile <aws-profile>    AWS CLI named profile (optional)
#   --skip-build               Skip `npm run build` and use existing web/dist/
#   --invalidate-all           Invalidate `/*` on CloudFront instead of core entrypoints only
#   --dry-run                  Preview S3 uploads and skip CloudFront invalidation

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_DIR="${ROOT_DIR}/web"
DIST_DIR="${WEB_DIR}/dist"

export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-ap-east-1}"

DEPLOY_ENV=""
BUCKET="${S3_BUCKET:-}"
DIST_ID="${CLOUDFRONT_DISTRIBUTION_ID:-}"
AWS_PROFILE_ARG=()
SKIP_BUILD=0
INVALIDATE_ALL=0
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env)
      DEPLOY_ENV="${2:-}"
      case "${DEPLOY_ENV}" in
        staging)
          BUCKET="hkbtl-staging-kcth-dev"
          DIST_ID="EY69L59657MZY"
          ;;
        prod|production)
          DEPLOY_ENV="prod"
          BUCKET="hkbtl-kcth-dev"
          DIST_ID="E3BFG7O273ATM0"
          ;;
        *)
          echo "ERROR: Invalid --env '${DEPLOY_ENV}'. Expected 'staging' or 'prod'." >&2
          exit 1
          ;;
      esac
      shift 2
      ;;
    --bucket)
      BUCKET="${2:-}"
      shift 2
      ;;
    --distribution-id)
      DIST_ID="${2:-}"
      shift 2
      ;;
    --profile)
      AWS_PROFILE_ARG=(--profile "${2:-}")
      shift 2
      ;;
    --skip-build)
      SKIP_BUILD=1
      shift
      ;;
    --invalidate-all)
      INVALIDATE_ALL=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "${BUCKET}" ]]; then
  echo "ERROR: Target not specified. Pass --env staging|prod, --bucket <name>, or set S3_BUCKET." >&2
  exit 1
fi

IS_STAGING=0
if [[ "${DEPLOY_ENV}" == "staging" || "${BUCKET}" == *staging* ]]; then
  IS_STAGING=1
fi

echo "[deploy-s3] Target: env=${DEPLOY_ENV:-custom} | bucket=s3://${BUCKET} | distribution=${DIST_ID:-none} | region=${AWS_DEFAULT_REGION}"

if ! command -v aws >/dev/null 2>&1; then
  echo "ERROR: AWS CLI ('aws') is not installed or not on PATH." >&2
  exit 1
fi

if [[ "${SKIP_BUILD}" -eq 0 ]]; then
  echo "[deploy-s3] Building frontend bundle (web/dist)..."
  npm --prefix "${WEB_DIR}" run build
fi

if [[ ! -f "${DIST_DIR}/index.html" ]]; then
  echo "ERROR: ${DIST_DIR}/index.html not found. Run without --skip-build first." >&2
  exit 1
fi

if [[ ! -d "${DIST_DIR}/data/details" ]]; then
  echo "ERROR: ${DIST_DIR}/data/details/ not found. Run the Python pipeline export first." >&2
  exit 1
fi

STAGE_DIR="$(mktemp -d -t hkcb-s3-stage-XXXXXX)"
cleanup() {
  rm -rf "${STAGE_DIR}"
}
trap cleanup EXIT

echo "[deploy-s3] Staging assets and pre-compressing text/JSON/GeoJSON with gzip -9..."
cp -a "${DIST_DIR}/." "${STAGE_DIR}/"

# Remove any stale monolithic file if present
rm -f "${STAGE_DIR}/data/building-details.json"

# Defense-in-depth: block all search & AI crawlers on staging deploys
if [[ "${IS_STAGING}" -eq 1 ]]; then
  echo "[deploy-s3] Staging mode — writing Disallow-all /robots.txt safeguard."
  printf 'User-agent: *\nDisallow: /\n' > "${STAGE_DIR}/robots.txt"
fi

# Pre-compress text/code/data assets IN PLACE so S3 object keys keep normal extensions
# while serving Content-Encoding: gzip (PMTiles is intentionally excluded for Range requests).
while IFS= read -r -d '' file; do
  gzip -9 -c "${file}" > "${file}.tmp.gz"
  mv "${file}.tmp.gz" "${file}"
done < <(find "${STAGE_DIR}" -type f \( \
  -name '*.js' -o -name '*.css' -o -name '*.json' -o -name '*.geojson' -o -name '*.svg' -o -name '*.html' \
\) -print0)

DRY_FLAG=()
if [[ "${DRY_RUN}" -eq 1 ]]; then
  DRY_FLAG=(--dryrun)
  echo "[deploy-s3] DRY-RUN MODE — no objects will be uploaded or invalidated."
fi

aws_s3() {
  aws "${AWS_PROFILE_ARG[@]}" s3 "$@" "${DRY_FLAG[@]}"
}

# 1. Immutable hashed JS & CSS bundles (1 year)
echo "[deploy-s3] Uploading /assets/* (JS/CSS, gzip, 1-year immutable cache)..."
aws_s3 sync "${STAGE_DIR}/assets/" "s3://${BUCKET}/assets/" \
  --exclude "*" --include "*.js" \
  --content-type "application/javascript; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "public, max-age=31536000, immutable"

aws_s3 sync "${STAGE_DIR}/assets/" "s3://${BUCKET}/assets/" \
  --exclude "*" --include "*.css" \
  --content-type "text/css; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "public, max-age=31536000, immutable"

aws_s3 sync "${STAGE_DIR}/assets/" "s3://${BUCKET}/assets/" \
  --exclude "*.js" --exclude "*.css" \
  --cache-control "public, max-age=31536000, immutable" \
  --delete

# 2. 256 sharded building detail JSON files (7-day cache, gzip)
echo "[deploy-s3] Uploading /data/details/* (256 shards, gzip, 7-day cache)..."
aws_s3 sync "${STAGE_DIR}/data/details/" "s3://${BUCKET}/data/details/" \
  --exclude "*" --include "*.json" \
  --content-type "application/json; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "public, max-age=604800" \
  --delete

# 3. Core JSON & GeoJSON manifests/indices (1-day cache, gzip)
echo "[deploy-s3] Uploading /data/*.json and /data/*.geojson (gzip, 1-day cache)..."
aws_s3 sync "${STAGE_DIR}/data/" "s3://${BUCKET}/data/" \
  --exclude "*" --include "*.json" --exclude "details/*" \
  --content-type "application/json; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "public, max-age=86400"

aws_s3 sync "${STAGE_DIR}/data/" "s3://${BUCKET}/data/" \
  --exclude "*" --include "*.geojson" \
  --content-type "application/geo+json; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "public, max-age=86400"

# 4. 3D PMTiles archive — MUST remain raw/uncompressed for HTTP 206 byte-Range requests
if [[ -f "${STAGE_DIR}/data/buildings-3d.pmtiles" ]]; then
  echo "[deploy-s3] Uploading /data/buildings-3d.pmtiles (raw binary for Range requests, 1-day cache)..."
  aws_s3 cp "${STAGE_DIR}/data/buildings-3d.pmtiles" "s3://${BUCKET}/data/buildings-3d.pmtiles" \
    --content-type "application/octet-stream" \
    --cache-control "public, max-age=86400"
fi

# 5. Any root static icons / SVGs (excluding HTML, TXT, XML, assets/, data/, and SEO subdirs)
if find "${STAGE_DIR}" -maxdepth 1 -type f -name '*.svg' | grep -q .; then
  aws_s3 sync "${STAGE_DIR}/" "s3://${BUCKET}/" \
    --exclude "*" --include "*.svg" --exclude "assets/*" --exclude "data/*" \
    --exclude "districts/*" --exclude "estates/*" --exclude "public-housing/*" \
    --content-type "image/svg+xml" \
    --content-encoding "gzip" \
    --cache-control "public, max-age=86400"
fi

aws_s3 sync "${STAGE_DIR}/" "s3://${BUCKET}/" \
  --exclude "*.html" --exclude "*.svg" --exclude "*.txt" --exclude "*.xml" \
  --exclude "assets/*" --exclude "data/*" \
  --exclude "districts/*" --exclude "estates/*" --exclude "public-housing/*" \
  --cache-control "public, max-age=86400"

# 5b. SEO & AI-discovery assets (robots.txt, llms.txt, sitemap.xml uncompressed; static HTML gzipped)
if [[ -f "${STAGE_DIR}/robots.txt" ]]; then
  echo "[deploy-s3] Uploading /robots.txt (text/plain, raw, 1-day cache)..."
  aws_s3 cp "${STAGE_DIR}/robots.txt" "s3://${BUCKET}/robots.txt" \
    --content-type "text/plain; charset=utf-8" \
    --cache-control "public, max-age=86400"
fi

if [[ -f "${STAGE_DIR}/llms.txt" ]]; then
  echo "[deploy-s3] Uploading /llms.txt (text/plain, raw, 1-day cache)..."
  aws_s3 cp "${STAGE_DIR}/llms.txt" "s3://${BUCKET}/llms.txt" \
    --content-type "text/plain; charset=utf-8" \
    --cache-control "public, max-age=86400"
fi

if [[ -f "${STAGE_DIR}/sitemap.xml" ]]; then
  echo "[deploy-s3] Uploading /sitemap.xml (application/xml, raw, 1-day cache)..."
  aws_s3 cp "${STAGE_DIR}/sitemap.xml" "s3://${BUCKET}/sitemap.xml" \
    --content-type "application/xml; charset=utf-8" \
    --cache-control "public, max-age=86400"
fi

if [[ -f "${STAGE_DIR}/directory.html" ]]; then
  echo "[deploy-s3] Uploading /directory.html (text/html, gzip, 1-day cache)..."
  aws_s3 cp "${STAGE_DIR}/directory.html" "s3://${BUCKET}/directory.html" \
    --content-type "text/html; charset=utf-8" \
    --content-encoding "gzip" \
    --cache-control "public, max-age=86400"
fi

for seo_dir in districts estates public-housing; do
  if [[ -d "${STAGE_DIR}/${seo_dir}" ]]; then
    echo "[deploy-s3] Uploading /${seo_dir}/*.html (text/html, gzip, 1-day cache)..."
    aws_s3 sync "${STAGE_DIR}/${seo_dir}/" "s3://${BUCKET}/${seo_dir}/" \
      --exclude "*" --include "*.html" \
      --content-type "text/html; charset=utf-8" \
      --content-encoding "gzip" \
      --cache-control "public, max-age=86400" \
      --delete
  fi
done

# 6. Upload index.html LAST with no-cache so clients always fetch fresh asset hashes
echo "[deploy-s3] Uploading /index.html (gzip, no-cache)..."
aws_s3 cp "${STAGE_DIR}/index.html" "s3://${BUCKET}/index.html" \
  --content-type "text/html; charset=utf-8" \
  --content-encoding "gzip" \
  --cache-control "no-cache, no-store, must-revalidate"

# 7. CloudFront cache invalidation
if [[ -n "${DIST_ID}" ]]; then
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "[deploy-s3] DRY-RUN: would invalidate CloudFront distribution ${DIST_ID}."
  else
    if [[ "${INVALIDATE_ALL}" -eq 1 ]]; then
      PATHS=("/*")
    else
      PATHS=(
        "/"
        "/index.html"
        "/og-image.png"
        "/favicon.ico"
        "/favicon-32x32.png"
        "/favicon-48x48.png"
        "/icon-192.png"
        "/apple-touch-icon.png"
        "/robots.txt"
        "/llms.txt"
        "/sitemap.xml"
        "/directory.html"
        "/districts/*"
        "/estates/*"
        "/public-housing/*"
        "/data/statistics.json"
        "/data/market-stats.json"
        "/data/metadata.json"
        "/data/search-index.json"
        "/data/buildings-points.geojson"
      )
    fi
    echo "[deploy-s3] Creating CloudFront invalidation on ${DIST_ID} (${#PATHS[@]} paths)..."
    aws "${AWS_PROFILE_ARG[@]}" cloudfront create-invalidation \
      --distribution-id "${DIST_ID}" \
      --paths "${PATHS[@]}" \
      --query 'Invalidation.{Id:Id,Status:Status}' \
      --output table
  fi
else
  echo "[deploy-s3] Note: CLOUDFRONT_DISTRIBUTION_ID not set — skipped CloudFront invalidation."
fi

echo "[deploy-s3] Done! S3 bucket s3://${BUCKET} is up to date."
