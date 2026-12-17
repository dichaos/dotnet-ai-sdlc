#!/usr/bin/env bash
set -euo pipefail

# Stage 1: Static Analysis, Automated Test Pyramid, Code Coverage (>=90%) & Zero Warnings
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
REPORT_DIR="${1:-$REPO_ROOT/deployments/reports/$(date +%Y-%m-%d)}"
mkdir -p "$REPORT_DIR/coverage"

CONFIG_FILE="$REPO_ROOT/ai-automations/rules/devsecops.config.json"
RUNSETTINGS="$SCRIPT_DIR/coverlet.runsettings"
PYTHON_BIN="${PYTHON_BIN:-python3}"

SLN_REL=""
WEB_REL=""
WEB_ENABLED="true"
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  SLN_REL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("solution_path",""))' "$CONFIG_FILE" 2>/dev/null || true)"
  WEB_REL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("frontend_path",""))' "$CONFIG_FILE" 2>/dev/null || true)"
  WEB_ENABLED="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(str(d.get("frontend_enabled", True)).lower())' "$CONFIG_FILE" 2>/dev/null || true)"
fi

if [ -z "$SLN_REL" ]; then
  FIRST_SLN="$(find "$REPO_ROOT" -maxdepth 3 \( -name "*.sln" -o -name "*.slnx" \) -not -path "*/node_modules/*" | head -n 1 || true)"
  if [ -n "$FIRST_SLN" ]; then
    SLN_REL="${FIRST_SLN#$REPO_ROOT/}"
  fi
fi

echo "==========================================================================="
echo "  [Stage 1] Static Analysis, Zero-Warning Build & Test Pyramid"
echo "  Report Dir: $REPORT_DIR"
echo "==========================================================================="

if [ -n "$SLN_REL" ] && [ -f "$REPO_ROOT/$SLN_REL" ]; then
  WORK_ROOT="$REPO_ROOT"
  STAGED_TMP=""
  # macOS APFS GoogleDrive/CloudStorage xattr workaround avoids MSB3021 clonefile errors
  if [[ "$REPO_ROOT" == *"/Library/CloudStorage/"* ]]; then
    STAGED_TMP="$(mktemp -d /tmp/ai-sdlc-dotnet-XXXXXX)"
    trap 'rm -rf "$STAGED_TMP"' EXIT
    echo "[INFO] Staging CloudStorage workspace to $STAGED_TMP for deterministic dotnet build/test..."
    rsync -a --exclude ".git" --exclude "node_modules" --exclude "bin" --exclude "obj" --exclude "reports" "$REPO_ROOT/" "$STAGED_TMP/"
    WORK_ROOT="$STAGED_TMP"
  fi

  SLN_PATH="$WORK_ROOT/$SLN_REL"
  echo "[1/4] Building .NET solution ($SLN_REL) with zero warnings..."
  dotnet restore "$SLN_PATH" --nologo
  dotnet build "$SLN_PATH" --no-restore --configuration Release --nologo -p:TreatWarningsAsErrors=true

  echo "[2/4] Running full .NET test suite + XPlat Code Coverage..."
  dotnet test "$SLN_PATH" \
    --no-build \
    --configuration Release \
    --nologo \
    --collect:"XPlat Code Coverage" \
    --settings "$RUNSETTINGS" \
    --results-directory "$REPORT_DIR/coverage" \
    --logger "trx;LogFileName=test-results.trx"

  echo "[3/4] Enforcing per-assembly Cobertura coverage gate..."
  "$PYTHON_BIN" "$SCRIPT_DIR/check-coverage.py" \
    --search-dir "$REPORT_DIR/coverage" \
    --output "$REPORT_DIR/coverage-summary.json" \
    --config "$CONFIG_FILE"
else
  echo "[WARN] No .sln/.slnx found — skipping .NET static analysis."
fi

# Optional Frontend SPA Oxlint + Vitest
if [ "$WEB_ENABLED" = "true" ] && [ -n "$WEB_REL" ] && [ -f "$REPO_ROOT/$WEB_REL/package.json" ]; then
  echo "[4/4] Running Frontend Oxlint (--deny-warnings) & Vitest suite in $WEB_REL..."
  pushd "$REPO_ROOT/$WEB_REL" >/dev/null
  if npx --no-install oxlint --version >/dev/null 2>&1; then
    npx oxlint -c "$SCRIPT_DIR/.oxlintrc.json" --deny-warnings --format json . > "$REPORT_DIR/oxlint-report.json"
  fi
  if npm run | grep -q "test"; then
    npm run test -- --run --reporter=json --outputFile="$REPORT_DIR/vitest-results.json" || npm test
  fi
  popd >/dev/null
fi

# Optional Stryker.NET Mutation Testing (configured via oss_tools.enable_stryker_mutation)
STRYKER_ENABLED="false"
STRYKER_MIN="80"
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  STRYKER_ENABLED="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(str((d.get("oss_tools") or {}).get("enable_stryker_mutation", False)).lower())' "$CONFIG_FILE" 2>/dev/null || echo "false")"
  STRYKER_MIN="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print((d.get("oss_tools") or {}).get("stryker_threshold_break", 80))' "$CONFIG_FILE" 2>/dev/null || echo "80")"
fi
if [ -f "$SCRIPT_DIR/run-stryker.py" ]; then
  STRYKER_ARGS=(--repo-root "${WORK_ROOT:-$REPO_ROOT}" --output-dir "$REPORT_DIR" --min-score "$STRYKER_MIN")
  [ "$STRYKER_ENABLED" = "true" ] && STRYKER_ARGS+=(--enabled)
  "$PYTHON_BIN" "$SCRIPT_DIR/run-stryker.py" "${STRYKER_ARGS[@]}"
fi

# Optional Python AI-Automations test suite
if [ -d "$REPO_ROOT/ai-automations/tests" ]; then
  echo "[INFO] Running AI-Automations Python tests..."
  "$PYTHON_BIN" -W error::DeprecationWarning -m unittest discover -s "$REPO_ROOT/ai-automations/tests" -v
fi

echo "[PASS] Stage 1 Static Analysis & Testing Pyramid passed."
