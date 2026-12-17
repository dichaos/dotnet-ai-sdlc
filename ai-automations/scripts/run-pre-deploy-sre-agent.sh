#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
REPORT_DIR="$REPO_ROOT/deployments/reports/$(date +%Y-%m-%d)"
TARGET="local"
PYTHON_BIN="${PYTHON_BIN:-python3}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    *) shift ;;
  esac
done

mkdir -p "$REPORT_DIR"
PROMPT_FILE="$REPORT_DIR/pre-deploy-sre-prompt.md"
REPORT_FILE="$REPORT_DIR/pre-deploy-sre-report.md"

"$PYTHON_BIN" "$SCRIPT_DIR/prepare_sre_agent_prompt.py" --repo-root "$REPO_ROOT" --target "$TARGET" --output "$PROMPT_FILE"
"$PYTHON_BIN" "$SCRIPT_DIR/run_antigravity_stage0_agent.py" --repo-root "$REPO_ROOT" --role sre --prompt-file "$PROMPT_FILE" --report-file "$REPORT_FILE" --dispatch
