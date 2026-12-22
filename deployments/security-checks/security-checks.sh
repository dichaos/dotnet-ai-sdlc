#!/usr/bin/env bash
set -euo pipefail

# Stage 2: Security & Compliance Gate
# Runs: [1/6] NuGet/npm SCA -> [2/6] OSS Security & SBOM (Gitleaks/DevSkim/OSV/Syft/Grype)
#       -> [3/6] Transitive Zero-Copyleft License Audit -> [4/6] .NET LTS & Dep Freshness
#       -> [5/6] SAST (Full OWASP + SOLID + Custom Rules Parity) -> [6/6] OWASP ZAP OpenAPI DAST
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
REPORT_DIR="${1:-$REPO_ROOT/deployments/reports/$(date +%Y-%m-%d)}"
RUN_DAST="${RUN_DAST:-false}"
STRICT_CI="${AI_SDLC_STRICT_CI:-false}"
SAST_ENGINE="${SAST_ENGINE:-auto}"
mkdir -p "$REPORT_DIR"

CONFIG_FILE="$REPO_ROOT/ai-automations/rules/devsecops.config.json"
PYTHON_BIN="${PYTHON_BIN:-python3}"

SEMGREP_IMAGE="semgrep/semgrep:1.189.0"
ZAP_IMAGE="ghcr.io/zaproxy/zaproxy:2.16.1"

echo "==========================================================================="
echo "  [Stage 2] Security & Compliance Gate (SCA + OSS/SBOM + License + Deps + SAST + DAST)"
echo "  Report Dir: $REPORT_DIR"
echo "==========================================================================="

echo "[1/6] Running NuGet & npm Software Composition Analysis (SCA)..."
"$PYTHON_BIN" "$SCRIPT_DIR/run-sca-scan.py" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"

echo "[2/6] Running Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV-Scanner, Syft SBOM, Grype)..."
OSS_SCRIPT="$SCRIPT_DIR/run-oss-security-tools.py"
if [ -f "$OSS_SCRIPT" ]; then
  OSS_ARGS=(--repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR")
  if [ "$STRICT_CI" = "true" ] || [ "$STRICT_CI" = "1" ]; then
    OSS_ARGS+=(--strict-ci --use-docker)
  fi
  "$PYTHON_BIN" "$OSS_SCRIPT" "${OSS_ARGS[@]}"
fi

echo "[3/6] Running Transitive Zero-Copyleft License Compliance check (NuGet + npm + CycloneDX SBOM)..."
"$PYTHON_BIN" "$SCRIPT_DIR/run-license-check.py" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"

echo "[4/6] Running .NET LTS & Dependency Freshness audit..."
DEP_SCRIPT="$REPO_ROOT/ai-automations/orchestration/check_and_update_dependencies.py"
if [ -f "$DEP_SCRIPT" ]; then
  "$PYTHON_BIN" "$DEP_SCRIPT" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR" || true
fi

echo "[4b/6] Running OpenAPI Breaking-Change Contract Gate (if baseline exists)..."
if [ -f "$SCRIPT_DIR/run-openapi-diff.py" ]; then
  "$PYTHON_BIN" "$SCRIPT_DIR/run-openapi-diff.py" --repo-root "$REPO_ROOT" --output-dir "$REPORT_DIR"
fi

echo "[5/6] Running SAST (Semgrep / Pinned Docker / Opengrep with OWASP + SOLID + Architecture Rules)..."
SOLID_RULES="$REPO_ROOT/deployments/static-analysis/csharp-solid-rules.yml"
CUSTOM_RULES="$REPO_ROOT/ai-automations/rules/custom-architecture.yml"
COMMUNITY_RULES_DIR="${OPENGREP_RULES_DIR:-$REPO_ROOT/ai-automations/rules/community}"
SAST_OUT="$REPORT_DIR/semgrep-report.json"

# Prefer full OWASP + security-audit parity (semgrep CLI -> pinned Docker semgrep -> opengrep)
if [ "$SAST_ENGINE" != "opengrep" ] && command -v semgrep >/dev/null 2>&1; then
  RULE_ARGS=(--config p/owasp-top-ten --config p/security-audit)
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "$SOLID_RULES")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "$CUSTOM_RULES")
  semgrep scan "${RULE_ARGS[@]}" --error --json "$REPO_ROOT" > "$SAST_OUT"
elif [ "$SAST_ENGINE" != "opengrep" ] && command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  RULE_ARGS=(--config p/owasp-top-ten --config p/security-audit)
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "/src/deployments/static-analysis/csharp-solid-rules.yml")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "/src/ai-automations/rules/custom-architecture.yml")
  docker run --rm -v "$REPO_ROOT:/src:ro" "$SEMGREP_IMAGE" semgrep scan "${RULE_ARGS[@]}" --error --json /src > "$SAST_OUT"
elif command -v opengrep >/dev/null 2>&1; then
  RULE_ARGS=()
  if [ -d "$COMMUNITY_RULES_DIR" ]; then
    RULE_ARGS+=(--config "$COMMUNITY_RULES_DIR")
  else
    echo "[WARN] opengrep fallback running custom SOLID/architecture rules only (no local OWASP community rule dir at $COMMUNITY_RULES_DIR)." >&2
  fi
  [ -f "$SOLID_RULES" ] && RULE_ARGS+=(--config "$SOLID_RULES")
  [ -f "$CUSTOM_RULES" ] && RULE_ARGS+=(--config "$CUSTOM_RULES")
  opengrep scan "${RULE_ARGS[@]}" --error --json "$REPO_ROOT" > "$SAST_OUT"
else
  if [ "$STRICT_CI" = "true" ] || [ "$STRICT_CI" = "1" ]; then
    echo "[FAILED] Strict CI mode requires semgrep, Docker, or opengrep for SAST." >&2
    exit 1
  fi
  echo "[WARN] Neither semgrep, Docker, nor opengrep was found for SAST; recording skipped status."
  echo '{"results": [], "skipped": true, "reason": "No SAST binary or Docker available"}' > "$SAST_OUT"
fi

echo "[6/6] Checking OWASP ZAP OpenAPI DAST..."
OPENAPI_URL="http://host.docker.internal:5000/swagger/v1/swagger.json"
HEALTH_URL="http://localhost:5000/health"
DAST_MODE="if-running"
if [ -f "$CONFIG_FILE" ] && command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  OPENAPI_URL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(d.get("openapi_url","http://host.docker.internal:5000/swagger/v1/swagger.json"))' "$CONFIG_FILE" 2>/dev/null || echo "$OPENAPI_URL")"
  HEALTH_URL="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(d.get("health_url","http://localhost:5000/health"))' "$CONFIG_FILE" 2>/dev/null || echo "$HEALTH_URL")"
  DAST_MODE="$("$PYTHON_BIN" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8-sig")); print(d.get("dast_mode","if-running"))' "$CONFIG_FILE" 2>/dev/null || echo "$DAST_MODE")"
fi

if [ "$RUN_DAST" = "true" ] || curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    [ -f "$SCRIPT_DIR/zap/zap-baseline.conf" ] && cp "$SCRIPT_DIR/zap/zap-baseline.conf" "$REPORT_DIR/zap-baseline.conf"
    DOCKER_NET_ARGS=()
    if [ "$(uname -s)" = "Linux" ]; then
      DOCKER_NET_ARGS+=(--add-host=host.docker.internal:host-gateway)
    fi
    ZAP_EXTRA_ARGS=()
    if [ -n "${ZAP_AUTH_HEADER_VALUE:-}" ]; then
      ZAP_HDR="${ZAP_AUTH_HEADER_NAME:-Authorization}"
      ZAP_EXTRA_ARGS+=(-z "-config replacer.full_list(0).description=auth -config replacer.full_list(0).enabled=true -config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstr=${ZAP_HDR} -config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement=${ZAP_AUTH_HEADER_VALUE}")
    fi
    docker run --rm "${DOCKER_NET_ARGS[@]}" -v "$REPORT_DIR:/zap/wrk" "$ZAP_IMAGE" \
      zap-api-scan.py -t "$OPENAPI_URL" -f openapi -c zap-baseline.conf -J zap-report.json "${ZAP_EXTRA_ARGS[@]}"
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
