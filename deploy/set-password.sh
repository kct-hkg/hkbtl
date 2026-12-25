#!/usr/bin/env bash
set -euo pipefail

# Safely set or reset HTTP Basic Auth credentials for HK ChronoBuild.
# Usage: bash deploy/set-password.sh [username]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
HTPASSWD="${REPO_DIR}/.htpasswd"
USER_NAME="${1:-herbert}"
TEST_URL="${TEST_URL:-https://hb1.arthropok.com/}"

read -rsp "Enter password for ${USER_NAME}: " PW1
echo
if [ -z "${PW1}" ]; then
  echo "ERROR: Password cannot be empty." >&2
  exit 1
fi

read -rsp "Confirm password for ${USER_NAME}: " PW2
echo
if [ "${PW1}" != "${PW2}" ]; then
  unset PW1 PW2
  echo "ERROR: Passwords do not match. Nothing changed." >&2
  exit 1
fi

HASH="$(printf '%s\n' "${PW1}" | openssl passwd -apr1 -stdin)"
# Write in-place so Docker single-file bind mount keeps the same inode
printf '%s:%s\n' "${USER_NAME}" "${HASH}" > "${HTPASSWD}"
chmod 644 "${HTPASSWD}"

# Reload Nginx if container is running (safe no-op otherwise)
if command -v docker >/dev/null 2>&1; then
  if docker --context default ps --format '{{.Names}}' 2>/dev/null | grep -qx 'hk-chronobuild'; then
    docker --context default exec hk-chronobuild nginx -s reload >/dev/null 2>&1 || true
  fi
fi

# Verify login live without exposing password on command line
HDR_FILE="$(mktemp)"
trap 'rm -f "${HDR_FILE}"; unset PW1 PW2 HASH' EXIT
chmod 600 "${HDR_FILE}"
PW_ENV="${PW1}" USER_ENV="${USER_NAME}" python3 -c '
import base64, os
token = base64.b64encode((os.environ["USER_ENV"] + ":" + os.environ["PW_ENV"]).encode("utf-8")).decode("ascii")
print("Authorization: Basic " + token)
' > "${HDR_FILE}"

CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H @"${HDR_FILE}" "${TEST_URL}" || echo "000")"
rm -f "${HDR_FILE}"
unset PW1 PW2 HASH

if [ "${CODE}" = "200" ]; then
  echo "OK: Password updated for '${USER_NAME}' and verified live (${TEST_URL} -> HTTP 200)."
else
  echo "WARNING: .htpasswd updated for '${USER_NAME}', but live check returned HTTP ${CODE} from ${TEST_URL}." >&2
  exit 1
fi
