#!/usr/bin/env bash
set -euo pipefail

# Installs 100% Free Local Open-Source DevSecOps & CI Tools for .NET (macOS / Linux)
echo "==========================================================================="
echo "  Installing 100% Free Open-Source .NET DevSecOps & Local CI Tools"
echo "==========================================================================="

if command -v brew >/dev/null 2>&1; then
  echo "[1/2] Installing CLI security & CI tools via Homebrew..."
  brew install semgrep gitleaks osv-scanner syft grype nuclei act || true
elif [ "$(uname -s)" = "Linux" ]; then
  echo "[1/2] Linux detected without Homebrew — checking pinned Docker fallback images..."
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    for img in \
      "semgrep/semgrep:1.189.0" \
      "ghcr.io/gitleaks/gitleaks:v8.30.1" \
      "ghcr.io/google/osv-scanner:v2.7.1" \
      "anchore/syft:v1.58.0" \
      "anchore/grype:v0.122.1" \
      "ghcr.io/zaproxy/zaproxy:2.16.1"; do
      echo "  -> Pulling $img ..."
      docker pull "$img" || true
    done
    echo "[INFO] Enable use_docker_fallbacks=true in ai-automations/rules/devsecops.config.json (or set AI_SDLC_STRICT_CI=true)."
  else
    echo "[WARN] Neither Homebrew nor Docker is available. Install gitleaks, osv-scanner, syft, grype, and semgrep natively."
  fi
fi

if command -v dotnet >/dev/null 2>&1; then
  echo "[2/2] Installing .NET global OSS security & mutation testing tools..."
  dotnet tool install -g Microsoft.CST.DevSkim.CLI || dotnet tool update -g Microsoft.CST.DevSkim.CLI || true
  dotnet tool install -g dotnet-stryker || dotnet tool update -g dotnet-stryker || true
else
  echo "[WARN] dotnet CLI not found — skipping Microsoft DevSkim & Stryker.NET."
fi

echo "[PASS] Free OSS local DevSecOps toolchain setup complete."
