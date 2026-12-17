#!/usr/bin/env bash
set -euo pipefail

# Executed on the remote Docker host by deploy.sh / deploy.ps1.
# Supports immutable prebuilt image promotion (DEPLOY_USE_PREBUILT=true + DEPLOY_IMAGE_TAG=<sha>)
# AND automatic rollback to the previous known-good image tag if the readiness healthcheck fails.
REMOTE_PATH="${REMOTE_PATH:-$(pwd)}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
HEALTH_URL="${HEALTH_URL:-http://localhost:5000/health}"
DEPLOY_USE_PREBUILT="${DEPLOY_USE_PREBUILT:-false}"
DEPLOY_IMAGE_TAG="${DEPLOY_IMAGE_TAG:-}"
ROLLBACK_FILE=".last-good-deploy-tag"

cd "$REMOTE_PATH"

if [ ! -f "$COMPOSE_FILE" ]; then
  echo "[FAILED] Remote compose file '$COMPOSE_FILE' not found in $REMOTE_PATH." >&2
  exit 1
fi

PREVIOUS_TAG=""
if [ -f "$ROLLBACK_FILE" ]; then
  PREVIOUS_TAG="$(cat "$ROLLBACK_FILE" || true)"
fi

# Snapshot currently running container image IDs for diagnostics / fallback
docker compose -f "$COMPOSE_FILE" images --format json > .previous-compose-images.json 2>/dev/null || true

if [ "$DEPLOY_USE_PREBUILT" = "true" ]; then
  echo "[Remote] Pulling immutable prebuilt images (tag=${DEPLOY_IMAGE_TAG:-default}) from $COMPOSE_FILE..."
  IMAGE_TAG="$DEPLOY_IMAGE_TAG" docker compose -f "$COMPOSE_FILE" pull
  IMAGE_TAG="$DEPLOY_IMAGE_TAG" docker compose -f "$COMPOSE_FILE" up -d --no-build --remove-orphans
else
  echo "[Remote] Building and starting containers from $COMPOSE_FILE..."
  docker compose -f "$COMPOSE_FILE" up -d --build --remove-orphans
fi

echo "[Remote] Verifying readiness healthcheck: $HEALTH_URL"
for _ in $(seq 1 20); do
  if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
    echo "[Remote PASS] Service healthy at $HEALTH_URL."
    if [ -n "$DEPLOY_IMAGE_TAG" ]; then
      printf '%s\n' "$DEPLOY_IMAGE_TAG" > "$ROLLBACK_FILE"
    fi
    exit 0
  fi
  sleep 3
done

echo "[Remote FAILED] Healthcheck timed out waiting for 200 OK at $HEALTH_URL." >&2
if [ "$DEPLOY_USE_PREBUILT" = "true" ] && [ -n "$PREVIOUS_TAG" ] && [ "$PREVIOUS_TAG" != "$DEPLOY_IMAGE_TAG" ]; then
  echo "[Remote ROLLBACK] Reverting to previous known-good image tag: $PREVIOUS_TAG" >&2
  IMAGE_TAG="$PREVIOUS_TAG" docker compose -f "$COMPOSE_FILE" pull || true
  IMAGE_TAG="$PREVIOUS_TAG" docker compose -f "$COMPOSE_FILE" up -d --no-build --remove-orphans || true
fi
exit 1
