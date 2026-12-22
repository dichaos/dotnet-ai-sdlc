#!/usr/bin/env bash
set -euo pipefail

# Stage 1: Static Analysis, Automated Test Pyramid, Code Coverage (Line + Branch) & Zero Warnings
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
DIFF_COVER_MIN="90"
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  SLN_REL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(d.get("solution_path",""))' "$CONFIG_FILE" 2>/dev/null || true)"
  WEB_REL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(d.get("frontend_path",""))' "$CONFIG_FILE" 2>/dev/null || true)"
  WEB_ENABLED="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(str(d.get("frontend_enabled", True)).lower())' "$CONFIG_FILE" 2>/dev/null || true)"
  DIFF_COVER_MIN="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(int(d.get("coverage_threshold_min", d.get("coverage_threshold", 90))))' "$CONFIG_FILE" 2>/dev/null || echo "90")"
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
  # Work around .NET 8 VSTest Linux ARM64 O_DIRECTORY errno 22 bug when using --blame-hang-timeout
  if [ "$(uname -s)" = "Linux" ] && { [ "$(uname -m)" = "aarch64" ] || [ "$(uname -m)" = "arm64" ]; }; then
    export VSTEST_DISABLE_ARTIFACTS_DIRECTORY_VERIFICATION="${VSTEST_DISABLE_ARTIFACTS_DIRECTORY_VERIFICATION:-1}"
  fi
  dotnet test "$SLN_PATH" \
    --no-build \
    --configuration Release \
    --nologo \
    --collect:"XPlat Code Coverage" \
    --settings "$RUNSETTINGS" \
    --blame-hang-timeout 60s \
    --results-directory "$REPORT_DIR/coverage" \
    --logger "trx;LogFilePrefix=test-results"

  echo "[3/4] Enforcing per-assembly Cobertura line & branch coverage gate..."
  "$PYTHON_BIN" "$SCRIPT_DIR/check-coverage.py" \
    --search-dir "$REPORT_DIR/coverage" \
    --output "$REPORT_DIR/coverage-summary.json" \
    --config "$CONFIG_FILE"

  # Differential line coverage on feature branches / PRs across ALL Cobertura XML files when diff-cover and base ref exist
  COV_FILES=()
  while IFS= read -r cov_file; do
    [ -n "$cov_file" ] && COV_FILES+=("$cov_file")
  done < <(find "$REPORT_DIR/coverage" -name "coverage.cobertura.xml" | sort)
  if [ "${#COV_FILES[@]}" -gt 0 ] && [ -d "$REPO_ROOT/.git" ] && "$PYTHON_BIN" -c "import diff_cover" >/dev/null 2>&1; then
    BASE_REF="${DIFF_COVER_BASE_BRANCH:-origin/main}"
    if git -C "$REPO_ROOT" rev-parse --verify "$BASE_REF" >/dev/null 2>&1; then
      echo "[3b/4] Checking differential coverage across ${#COV_FILES[@]} Cobertura file(s) against $BASE_REF (min ${DIFF_COVER_MIN}%)..."
      "$PYTHON_BIN" -m diff_cover.diff_cover_tool "${COV_FILES[@]}" --compare-branch="$BASE_REF" --fail-under="$DIFF_COVER_MIN"
    fi
  fi
else
  echo "[WARN] No .sln/.slnx found — skipping .NET static analysis."
fi

# Optional Frontend SPA Oxlint + Vitest (no watch-mode fallback!)
if [ "$WEB_ENABLED" = "true" ] && [ -n "$WEB_REL" ] && [ -f "$REPO_ROOT/$WEB_REL/package.json" ]; then
  echo "[4/4] Running Frontend Oxlint (--deny-warnings) & Vitest suite in $WEB_REL..."
  pushd "$REPO_ROOT/$WEB_REL" >/dev/null
  if npx --no-install oxlint --version >/dev/null 2>&1; then
    npx oxlint -c "$SCRIPT_DIR/.oxlintrc.json" --deny-warnings --format json . > "$REPORT_DIR/oxlint-report.json"
  fi
  if npm run | grep -q "test"; then
    npm run test -- --run --reporter=json --outputFile="$REPORT_DIR/vitest-results.json"
  fi
  popd >/dev/null
fi

# Optional Stryker.NET Mutation Testing (supports differential PR --since:<branch>)
STRYKER_ENABLED="false"
STRYKER_MIN="80"
STRYKER_SINCE=""
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  STRYKER_ENABLED="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(str((d.get("oss_tools") or {}).get("enable_stryker_mutation", False)).lower())' "$CONFIG_FILE" 2>/dev/null || echo "false")"
  STRYKER_MIN="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print((d.get("oss_tools") or {}).get("stryker_threshold_break", 80))' "$CONFIG_FILE" 2>/dev/null || echo "80")"
  STRYKER_SINCE="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print((d.get("oss_tools") or {}).get("stryker_since_branch", ""))' "$CONFIG_FILE" 2>/dev/null || true)"
fi
if [ -f "$SCRIPT_DIR/run-stryker.py" ]; then
  STRYKER_ARGS=(--repo-root "${WORK_ROOT:-$REPO_ROOT}" --output-dir "$REPORT_DIR" --min-score "$STRYKER_MIN")
  [ "$STRYKER_ENABLED" = "true" ] && STRYKER_ARGS+=(--enabled)
  [ -n "$STRYKER_SINCE" ] && STRYKER_ARGS+=(--since "$STRYKER_SINCE")
  "$PYTHON_BIN" "$SCRIPT_DIR/run-stryker.py" "${STRYKER_ARGS[@]}"
fi

# Python AI-Automations test suite (emits unittest-results.json for HTML report)
if [ -d "$REPO_ROOT/ai-automations/tests" ]; then
  echo "[INFO] Running AI-Automations Python tests..."
  "$PYTHON_BIN" "$SCRIPT_DIR/run-python-tests.py" \
    --tests-dir "$REPO_ROOT/ai-automations/tests" \
    --output "$REPORT_DIR/unittest-results.json"
fi

echo "[PASS] Stage 1 Static Analysis & Testing Pyramid passed."
