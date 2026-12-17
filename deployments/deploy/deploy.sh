#!/usr/bin/env bash
set -euo pipefail

# Generalized Stage 3 Deployment Runner:
#   - Local Docker Compose (`local` / `docker-compose-local`)
#   - Remote SSH Docker Host (`remote` / `docker-compose-ssh`, with rollback)
#   - Pluggable Cloud / Higher Environments (`staging`, `prod`, `cloud`, etc. via `deploy_provider` + `deploy_command`:
#     GCP Cloud Run / GKE, AWS ECS / App Runner / EKS, Azure Container Apps / AKS, Terraform / Pulumi / Helm)
# Populated per-project via: python3 ai-automations/orchestration/setup_deployment_env.py --write
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DEPLOY_CFG="$SCRIPT_DIR/deploy.config.json"
if [ -z "${PYTHON_BIN:-}" ]; then
  if command -v python3 >/dev/null 2>&1 && python3 -c "pass" >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  else
    PYTHON_BIN="python"
  fi
fi

# Translate MSYS2/Git-Bash POSIX paths (/c/...) for native Windows Python if cygpath is present
PY_DEPLOY_CFG="$DEPLOY_CFG"
PY_SCRIPT_DIR="$SCRIPT_DIR"
if command -v cygpath >/dev/null 2>&1; then
  PY_DEPLOY_CFG="$(cygpath -m "$DEPLOY_CFG")"
  PY_SCRIPT_DIR="$(cygpath -m "$SCRIPT_DIR")"
fi

TARGET_OVERRIDE="${1:-}"

if [ ! -f "$DEPLOY_CFG" ]; then
  echo "[FAILED] Missing $DEPLOY_CFG. Run the setup-deployment-env skill or setup_deployment_env.py first." >&2
  exit 1
fi

read_env_field() {
  "$PYTHON_BIN" -c '
import json, sys
cfg = json.load(open(sys.argv[1], encoding="utf-8-sig"))
target = sys.argv[2] or cfg.get("deploy_target", "local")
field = sys.argv[3]
default = sys.argv[4]
envs = cfg.get("environments") or {}
env_obj = envs.get(target) if isinstance(envs, dict) else None
if isinstance(env_obj, dict) and field in env_obj and env_obj[field] not in (None, ""):
    print(env_obj[field])
else:
    val = cfg.get(field, default)
    print(default if val is None else val)
' "$PY_DEPLOY_CFG" "$TARGET_OVERRIDE" "$1" "${2:-}"
}

PROJECT_NAME="$(read_env_field project_name DotNetApp)"
DEPLOY_TARGET="${TARGET_OVERRIDE:-$(read_env_field deploy_target local)}"
DEPLOY_PROVIDER="$(read_env_field deploy_provider "")"
DEPLOY_COMMAND="$(read_env_field deploy_command "")"
POST_HEALTH_URL="$(read_env_field post_deploy_health_url "")"
COMPOSE_FILE="$(read_env_field compose_file docker-compose.yml)"
OBS_COMPOSE="$(read_env_field observability_compose_file ai-automations/observability/docker-compose.observability.yml)"
TARGET_HOST="$(read_env_field target_host localhost)"
SSH_PORT="$(read_env_field ssh_port 22)"
SSH_USER="$(read_env_field ssh_user "")"
REMOTE_PATH="$(read_env_field remote_path "")"
HEALTH_URL="$(read_env_field health_url http://localhost:5000/health)"
DEPLOY_USE_PREBUILT="${DEPLOY_USE_PREBUILT:-false}"
DEPLOY_IMAGE_TAG="${DEPLOY_IMAGE_TAG:-$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo latest)}"

if [ -z "$DEPLOY_PROVIDER" ] || { [ "$DEPLOY_TARGET" = "remote" ] && [ "$DEPLOY_PROVIDER" = "docker-compose-local" ]; }; then
  if [ "$DEPLOY_TARGET" = "local" ]; then
    DEPLOY_PROVIDER="docker-compose-local"
  elif [ -n "$DEPLOY_COMMAND" ]; then
    DEPLOY_PROVIDER="custom-command"
  else
    DEPLOY_PROVIDER="docker-compose-ssh"
  fi
fi

echo "==========================================================================="
echo "  [Stage 3] Deploying target='$DEPLOY_TARGET' provider='$DEPLOY_PROVIDER'"
echo "  Config : $DEPLOY_CFG"
echo "==========================================================================="

if [ "$DEPLOY_TARGET" = "local" ] && [ "$DEPLOY_PROVIDER" = "docker-compose-local" ]; then
  APP_STARTED=false
  if [ -f "$REPO_ROOT/$COMPOSE_FILE" ]; then
    echo "[Deploy] Starting local Docker Compose ($COMPOSE_FILE)..."
    docker compose -f "$REPO_ROOT/$COMPOSE_FILE" up -d --build
    APP_STARTED=true
  else
    echo "[WARN] Application compose file '$COMPOSE_FILE' not found — starting observability stack only if present."
  fi

  if [ -f "$REPO_ROOT/$OBS_COMPOSE" ]; then
    echo "[Deploy] Ensuring always-on Grafana + Loki + Prometheus + Tempo stack is up ($OBS_COMPOSE)..."
    docker compose -f "$REPO_ROOT/$OBS_COMPOSE" up -d
  fi

  if [ "$APP_STARTED" = "true" ] && [ -n "$HEALTH_URL" ]; then
    echo "[Deploy] Probing healthcheck: $HEALTH_URL"
    for _ in $(seq 1 15); do
      if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
        echo "[PASS] Healthcheck succeeded ($HEALTH_URL)."
        exit 0
      fi
      sleep 2
    done
    echo "[FAILED] Local deployment healthcheck did not return 200 within 30s at $HEALTH_URL." >&2
    exit 1
  fi
  exit 0
fi

# Pluggable Cloud / Higher-Environment Provider (GCP / AWS / Azure / Kubernetes / Serverless / Custom IaC)
if [ "$DEPLOY_PROVIDER" != "docker-compose-ssh" ] || [ -n "$DEPLOY_COMMAND" ]; then
  if [ -z "$DEPLOY_COMMAND" ]; then
    echo "[FAILED] Higher-environment provider '$DEPLOY_PROVIDER' (target='$DEPLOY_TARGET') requires 'deploy_command' in $DEPLOY_CFG." >&2
    echo "         Run the 'setup-deployment-env' skill or see docs/CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md." >&2
    exit 1
  fi

  echo "[Deploy] Executing configured cloud/higher-environment command for '$DEPLOY_TARGET' ($DEPLOY_PROVIDER)..."
  (
    cd "$REPO_ROOT"
    export PROJECT_NAME DEPLOY_TARGET DEPLOY_PROVIDER DEPLOY_IMAGE_TAG
    bash -c "$DEPLOY_COMMAND"
  )

  PROBE_URL="${POST_HEALTH_URL:-}"
  if [ -n "$PROBE_URL" ]; then
    echo "[Deploy] Probing post-deploy readiness healthcheck: $PROBE_URL"
    for _ in $(seq 1 20); do
      if curl -fsS --max-time 5 "$PROBE_URL" >/dev/null 2>&1; then
        echo "[PASS] Higher-environment healthcheck succeeded ($PROBE_URL)."
        exit 0
      fi
      sleep 3
    done
    echo "[FAILED] Higher-environment healthcheck timed out at $PROBE_URL." >&2
    exit 1
  fi

  echo "[PASS] Higher-environment deployment ($DEPLOY_TARGET / $DEPLOY_PROVIDER) finished cleanly."
  exit 0
fi

# Remote SSH Docker Deployment Mode (`docker-compose-ssh`)
if [ -z "$TARGET_HOST" ] || [ "$TARGET_HOST" = "localhost" ] || [ -z "$SSH_USER" ] || [ -z "$REMOTE_PATH" ]; then
  echo "[FAILED] Remote SSH deployment requires 'target_host', 'ssh_user', and 'remote_path' in $DEPLOY_CFG." >&2
  echo "         Use the 'setup-deployment-env' skill (docs/prompts/SETUP_DEPLOYMENT_PROMPT.md) first." >&2
  exit 1
fi

"$PYTHON_BIN" "$PY_SCRIPT_DIR/generate-production-config.py" --deploy-config "$PY_DEPLOY_CFG" --output "$PY_SCRIPT_DIR/production-config.json"

SSH_OPTS=(-p "$SSH_PORT" -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
Q_REMOTE_PATH="$(printf '%q' "$REMOTE_PATH")"
Q_COMPOSE_FILE="$(printf '%q' "$COMPOSE_FILE")"
Q_HEALTH_URL="$(printf '%q' "$HEALTH_URL")"
Q_USE_PREBUILT="$(printf '%q' "$DEPLOY_USE_PREBUILT")"
Q_IMAGE_TAG="$(printf '%q' "$DEPLOY_IMAGE_TAG")"

echo "[Deploy] Syncing workspace to $SSH_USER@$TARGET_HOST:$REMOTE_PATH (port $SSH_PORT)..."
ssh "${SSH_OPTS[@]}" "$SSH_USER@$TARGET_HOST" "mkdir -p $Q_REMOTE_PATH"
rsync -az --delete \
  --exclude ".git" \
  --exclude ".env" \
  --exclude ".env.*" \
  --exclude ".venv" \
  --exclude "venv" \
  --exclude ".agents" \
  --exclude "ai-automations/state" \
  --exclude "node_modules" \
  --exclude "bin" \
  --exclude "obj" \
  --exclude "deployments/reports" \
  --exclude "*.log" \
  -e "ssh -p $SSH_PORT -o BatchMode=yes -o StrictHostKeyChecking=accept-new" \
  "$REPO_ROOT/" "$SSH_USER@$TARGET_HOST:$REMOTE_PATH/"

echo "[Deploy] Triggering remote-deploy.sh on $TARGET_HOST..."
ssh "${SSH_OPTS[@]}" "$SSH_USER@$TARGET_HOST" \
  "REMOTE_PATH=$Q_REMOTE_PATH COMPOSE_FILE=$Q_COMPOSE_FILE HEALTH_URL=$Q_HEALTH_URL DEPLOY_USE_PREBUILT=$Q_USE_PREBUILT DEPLOY_IMAGE_TAG=$Q_IMAGE_TAG bash $Q_REMOTE_PATH/deployments/deploy/remote-deploy.sh"
