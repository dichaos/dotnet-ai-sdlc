#!/usr/bin/env bash
set -euo pipefail

# Stage 2: Security Checks (NuGet/npm SCA, Zero-Copyleft License Audit,
# .NET LTS & Dependency Freshness, Semgrep/Opengrep SAST, and OWASP ZAP OpenAPI DAST)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
REPORT_DIR="${1:-$REPO_ROOT/deployments/reports/$(date +%Y-%m-%d)}"
RUN_DAST="${RUN_DAST:-false}"
mkdir -p "$REPORT_DIR"

CONFIG_FILE="$REPO_ROOT/ai-automations/rules/devsecops.config.json"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "==========================================================================="
echo "  [Stage 2] Security & Compliance Gate (SCA + License + Deps + SAST + DAST)"
echo "  Report Dir: $REPORT_DIR"
echo "==========================================================================="

echo "[1/5] Running NuGet & npm Software Composition Analysis (SCA)..."
"$PYTHON_BIN" "$SCRIPT_DIR/run-sca-scan.py" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"

echo "[2/5] Running Zero-Copyleft License Compliance check..."
"$PYTHON_BIN" "$SCRIPT_DIR/run-license-check.py" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"

echo "[3/5] Running .NET LTS & Dependency Freshness audit..."
DEP_SCRIPT="$REPO_ROOT/ai-automations/orchestration/check_and_update_dependencies.py"
if [ -f "$DEP_SCRIPT" ]; then
  "$PYTHON_BIN" "$DEP_SCRIPT" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR" || true
fi

echo "[4/6] Running Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV-Scanner, Syft SBOM, Grype)..."
OSS_SCRIPT="$SCRIPT_DIR/run-oss-security-tools.py"
if [ -f "$OSS_SCRIPT" ]; then
  "$PYTHON_BIN" "$OSS_SCRIPT" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"
fi

echo "[5/6] Running SAST (Opengrep / Semgrep)..."
SOLID_RULES="$REPO_ROOT/deployments/static-analysis/csharp-solid-rules.yml"
CUSTOM_RULES="$REPO_ROOT/ai-automations/rules/custom-architecture.yml"
SAST_OUT="$REPORT_DIR/semgrep-report.json"

if command -v opengrep >/dev/null 2>&1; then
  RULE_ARGS=()
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "$SOLID_RULES")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "$CUSTOM_RULES")
  opengrep scan "${RULE_ARGS[@]}" --error --json "$REPO_ROOT" > "$SAST_OUT"
elif command -v semgrep >/dev/null 2>&1; then
  RULE_ARGS=(--config p/owasp-top-ten --config p/security-audit)
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "$SOLID_RULES")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "$CUSTOM_RULES")
  semgrep scan "${RULE_ARGS[@]}" --error --json "$REPO_ROOT" > "$SAST_OUT"
elif command -v docker >/dev/null 2>&1; then
  RULE_ARGS=(--config p/owasp-top-ten --config p/security-audit)
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "/src/deployments/static-analysis/csharp-solid-rules.yml")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "/src/ai-automations/rules/custom-architecture.yml")
  docker run --rm -v "$REPO_ROOT:/src:ro" semgrep/semgrep semgrep scan "${RULE_ARGS[@]}" --error --json /src > "$SAST_OUT"
else
  echo "[WARN] Neither opengrep, semgrep, nor Docker was found for SAST; recording skipped status."
  echo '{"results": [], "skipped": true, "reason": "No SAST binary or Docker available"}' > "$SAST_OUT"
fi

echo "[5/5] Checking OWASP ZAP OpenAPI DAST..."
OPENAPI_URL="http://host.docker.internal:5000/swagger/v1/swagger.json"
HEALTH_URL="http://localhost:5000/health"
DAST_MODE="if-running"
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  OPENAPI_URL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("openapi_url","http://host.docker.internal:5000/swagger/v1/swagger.json"))' "$CONFIG_FILE" 2>/dev/null || echo "$OPENAPI_URL")"
  HEALTH_URL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("health_url","http://localhost:5000/health"))' "$CONFIG_FILE" 2>/dev/null || echo "$HEALTH_URL")"
  DAST_MODE="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("dast_mode","if-running"))' "$CONFIG_FILE" 2>/dev/null || echo "$DAST_MODE")"
fi

if [ "$RUN_DAST" = "true" ] || curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
  if command -v docker >/dev/null 2>&1; then
    [ -f "$SCRIPT_DIR/zap/zap-baseline.conf" ] && cp "$SCRIPT_DIR/zap/zap-baseline.conf" "$REPORT_DIR/zap-baseline.conf"
    DOCKER_NET_ARGS=()
    if [ "$(uname -s)" = "Linux" ]; then
      DOCKER_NET_ARGS+=(--add-host=host.docker.internal:host-gateway)
    fi
    docker run --rm "${DOCKER_NET_ARGS[@]}" -v "$REPORT_DIR:/zap/wrk" zaproxy/zap-stable \
      zap-api-scan.py -t "$OPENAPI_URL" -f openapi -c zap-baseline.conf -J zap-report.json
  else
    echo '{"site": [], "skipped": true, "reason": "Docker unavailable"}' > "$REPORT_DIR/zap-report.json"
  fi
elif [ "$DAST_MODE" = "required" ]; then
  echo "[FAILED] dast_mode=required in $CONFIG_FILE, but API is unreachable at $HEALTH_URL." >&2
  exit 1
else
  echo "[INFO] Local API not running at $HEALTH_URL (dast_mode=$DAST_MODE) — skipping live ZAP DAST."
  echo '{"site": [], "skipped": true, "reason": "Target API offline"}' > "$REPORT_DIR/zap-report.json"
fi

echo "[PASS] Stage 2 Security Checks completed."
