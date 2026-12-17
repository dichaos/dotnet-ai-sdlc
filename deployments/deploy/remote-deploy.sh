#!/usr/bin/env bash
set -euo pipefail

# Executed on the remote Docker host by deploy.sh / deploy.ps1.
# Expects REMOTE_PATH, COMPOSE_FILE, and HEALTH_URL.
REMOTE_PATH="${REMOTE_PATH:-$(pwd)}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
HEALTH_URL="${HEALTH_URL:-http://localhost:5000/health}"

cd "$REMOTE_PATH"

if [ ! -f "$COMPOSE_FILE" ]; then
  echo "[FAILED] Remote compose file '$COMPOSE_FILE' not found in $REMOTE_PATH." >&2
  exit 1
fi

echo "[Remote] Pulling/building and starting containers from $COMPOSE_FILE..."
docker compose -f "$COMPOSE_FILE" up -d --build --remove-orphans

echo "[Remote] Verifying healthcheck: $HEALTH_URL"
for i in $(seq 1 20); do
  if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
    echo "[Remote PASS] Service healthy at $HEALTH_URL."
    exit 0
  fi
  sleep 3
done

echo "[Remote WARN] Healthcheck timed out waiting for 200 OK at $HEALTH_URL." >&2
exit 1
