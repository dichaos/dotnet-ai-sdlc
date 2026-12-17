#!/usr/bin/env bash
set -euo pipefail

# Generalized Stage 3 Deployment Runner (Local Docker Compose OR Configured Remote SSH Host).
# Populated per-project via: python3 ai-automations/orchestration/setup_deployment_env.py --write
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DEPLOY_CFG="$SCRIPT_DIR/deploy.config.json"
PYTHON_BIN="${PYTHON_BIN:-python3}"

TARGET_OVERRIDE="${1:-}"

if [ ! -f "$DEPLOY_CFG" ]; then
  echo "[FAILED] Missing $DEPLOY_CFG. Run the setup-deployment-env skill or setup_deployment_env.py first." >&2
  exit 1
fi

read_cfg() {
  "$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get(sys.argv[2], sys.argv[3]))' "$DEPLOY_CFG" "$1" "${2:-}"
}

DEPLOY_TARGET="${TARGET_OVERRIDE:-$(read_cfg deploy_target local)}"
COMPOSE_FILE="$(read_cfg compose_file docker-compose.yml)"
OBS_COMPOSE="$(read_cfg observability_compose_file ai-automations/observability/docker-compose.observability.yml)"
TARGET_HOST="$(read_cfg target_host localhost)"
SSH_PORT="$(read_cfg ssh_port 22)"
SSH_USER="$(read_cfg ssh_user "")"
REMOTE_PATH="$(read_cfg remote_path "")"
HEALTH_URL="$(read_cfg health_url http://localhost:5000/health)"

echo "==========================================================================="
echo "  [Stage 3] Deploying ($DEPLOY_TARGET) using $DEPLOY_CFG"
echo "==========================================================================="

if [ "$DEPLOY_TARGET" = "local" ]; then
  if [ -f "$REPO_ROOT/$COMPOSE_FILE" ]; then
    echo "[Deploy] Starting local Docker Compose ($COMPOSE_FILE)..."
    docker compose -f "$REPO_ROOT/$COMPOSE_FILE" up -d --build
  else
    echo "[WARN] Application compose file '$COMPOSE_FILE' not found — starting observability stack only if present."
  fi

  if [ -f "$REPO_ROOT/$OBS_COMPOSE" ]; then
    echo "[Deploy] Ensuring always-on Grafana + Loki + Prometheus stack is up ($OBS_COMPOSE)..."
    docker compose -f "$REPO_ROOT/$OBS_COMPOSE" up -d
  fi

  if [ -n "$HEALTH_URL" ]; then
    echo "[Deploy] Probing healthcheck: $HEALTH_URL"
    for i in $(seq 1 15); do
      if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
        echo "[PASS] Healthcheck succeeded ($HEALTH_URL)."
        exit 0
      fi
      sleep 2
    done
    echo "[WARN] Healthcheck did not return 200 within 30s at $HEALTH_URL."
  fi
  exit 0
fi

# Remote SSH Deployment Mode
if [ -z "$TARGET_HOST" ] || [ "$TARGET_HOST" = "localhost" ] || [ -z "$SSH_USER" ] || [ -z "$REMOTE_PATH" ]; then
  echo "[FAILED] Remote deployment requires 'target_host', 'ssh_user', and 'remote_path' in $DEPLOY_CFG." >&2
  echo "         Use the 'setup-deployment-env' skill (docs/prompts/SETUP_DEPLOYMENT_PROMPT.md) first." >&2
  exit 1
fi

"$PYTHON_BIN" "$SCRIPT_DIR/generate-production-config.py" --deploy-config "$DEPLOY_CFG" --output "$SCRIPT_DIR/production-config.json"

echo "[Deploy] Syncing workspace to $SSH_USER@$TARGET_HOST:$REMOTE_PATH (port $SSH_PORT)..."
ssh -p "$SSH_PORT" "$SSH_USER@$TARGET_HOST" "mkdir -p '$REMOTE_PATH'"
rsync -az --delete \
  --exclude ".git" \
  --exclude "node_modules" \
  --exclude "bin" \
  --exclude "obj" \
  --exclude "deployments/reports" \
  -e "ssh -p $SSH_PORT" \
  "$REPO_ROOT/" "$SSH_USER@$TARGET_HOST:$REMOTE_PATH/"

echo "[Deploy] Triggering remote-deploy.sh on $TARGET_HOST..."
ssh -p "$SSH_PORT" "$SSH_USER@$TARGET_HOST" \
  "REMOTE_PATH='$REMOTE_PATH' COMPOSE_FILE='$COMPOSE_FILE' HEALTH_URL='$HEALTH_URL' bash '$REMOTE_PATH/deployments/deploy/remote-deploy.sh'"
