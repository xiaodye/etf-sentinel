#!/usr/bin/env bash
set -euo pipefail

export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
EXPECTED_SHA="${1:-}"
WEB_PORT="${WEB_PORT:-8765}"
BASE_URL="${BASE_URL:-http://127.0.0.1:${WEB_PORT}}"
HEALTH_URL="${HEALTH_URL:-${BASE_URL}/api/health}"
WEB_URL="${WEB_URL:-${BASE_URL}/}"

cd "${REPO_DIR}"

CURRENT_SHA="$(git rev-parse HEAD)"
echo "==> Deploying etf-sentinel @ ${CURRENT_SHA}"
if [ -n "${EXPECTED_SHA}" ] && [ "${CURRENT_SHA}" != "${EXPECTED_SHA}" ]; then
  echo "WARNING: Checked-out HEAD (${CURRENT_SHA}) differs from triggering SHA (${EXPECTED_SHA})"
fi

echo "==> Building and restarting web (Nginx) + api (FastAPI) containers via docker compose"
docker compose up -d --build --remove-orphans

echo "==> Waiting for ${HEALTH_URL} and ${WEB_URL} to report healthy..."
for i in $(seq 1 30); do
  if RESP="$(curl -fsS --max-time 3 "${HEALTH_URL}" 2>/dev/null)"; then
    if printf '%s' "${RESP}" | grep -q '"status":"ok"'; then
      if WEB_HTML="$(curl -fsS --max-time 3 "${WEB_URL}" 2>/dev/null)" && printf '%s' "${WEB_HTML}" | grep -qi '<html'; then
        echo "==> Service healthy after $((i * 2))s:"
        echo "${RESP}"
        exit 0
      fi
    fi
  fi
  sleep 2
done

echo "::error::etf-sentinel failed health check after 60s"
docker compose ps -a || true
docker compose logs --tail 60 || true
exit 1
