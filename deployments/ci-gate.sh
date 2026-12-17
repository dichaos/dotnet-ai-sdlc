#!/usr/bin/env bash
set -euo pipefail

# Master CI Gate Runner for .NET AI-SDLC Projects (Linux / macOS)
# Runs Stages 0 -> 1 -> 2 -> collate-report (--fail-on-gate) -> Stage 3 Deployment.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TODAY="$(date +%Y-%m-%d)"
REPORT_DIR="$REPO_ROOT/deployments/reports/$TODAY"
PYTHON_BIN="${PYTHON_BIN:-python3}"

DEPLOY_TARGET="${DEPLOY_TARGET:-local}"
SKIP_DEPLOY=false
RUN_PRE_AGENTS=false
OPEN_REPORT=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) DEPLOY_TARGET="$2"; shift 2 ;;
    --skip-deploy) SKIP_DEPLOY=true; shift ;;
    --with-pre-agents) RUN_PRE_AGENTS=true; shift ;;
    --open-report) OPEN_REPORT=true; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

mkdir -p "$REPORT_DIR"
echo "==========================================================================="
echo "  Master CI Quality & Security Gate (.NET AI-SDLC)"
echo "  Repo   : $REPO_ROOT"
echo "  Target : $DEPLOY_TARGET (skip-deploy=$SKIP_DEPLOY)"
echo "  Report : $REPORT_DIR"
echo "==========================================================================="

if [ "$RUN_PRE_AGENTS" = "true" ]; then
  for s in run-pre-deploy-docs-sync.sh run-pre-deploy-sre-agent.sh run-pre-deploy-qa-engineer.sh; do
    if [ -x "$REPO_ROOT/ai-automations/scripts/$s" ] || [ -f "$REPO_ROOT/ai-automations/scripts/$s" ]; then
      bash "$REPO_ROOT/ai-automations/scripts/$s" --target "$DEPLOY_TARGET" --report-dir "$REPORT_DIR"
    fi
  done
fi

# Clean old archived daily folders (keeps latest 10)
bash "$SCRIPT_DIR/reports/cleanup-reports.sh" 10 || true

# Stage 1: Build, Zero Warnings, Test Pyramid & Cobertura Coverage Gate
bash "$SCRIPT_DIR/static-analysis/static-analysis.sh" "$REPORT_DIR"

# Stage 2: Security & Compliance Gate (SCA + License + Deps + SAST + optional DAST)
bash "$SCRIPT_DIR/security-checks/security-checks.sh" "$REPORT_DIR"

# Compile unified HTML Release Gate Report BEFORE deploying (--fail-on-gate enforces zero bypass)
COLLATE_ARGS=(--repo-root "$REPO_ROOT" --report-dir "$REPORT_DIR" --fail-on-gate)
if [ "$OPEN_REPORT" = "true" ]; then
  COLLATE_ARGS+=(--open)
fi
"$PYTHON_BIN" "$SCRIPT_DIR/reports/collate-report.py" "${COLLATE_ARGS[@]}"

if [ "$SKIP_DEPLOY" = "true" ]; then
  echo "[PASS] CI Gate dry-run finished cleanly (--skip-deploy). Report: $REPORT_DIR/release-report.html"
  exit 0
fi

# Stage 3: Execute configured local or remote deployment
bash "$SCRIPT_DIR/deploy/deploy.sh" "$DEPLOY_TARGET"
echo "[PASS] Full CI Gate + Deployment ($DEPLOY_TARGET) completed successfully."
