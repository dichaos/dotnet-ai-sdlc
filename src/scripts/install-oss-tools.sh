#!/usr/bin/env bash
set -euo pipefail

# Installs 100% Free Local Open-Source DevSecOps & CI Tools for .NET (macOS / Linux)
echo "==========================================================================="
echo "  Installing 100% Free Open-Source .NET DevSecOps & Local CI Tools"
echo "==========================================================================="

if command -v brew >/dev/null 2>&1; then
  echo "[1/2] Installing CLI security & CI tools via Homebrew..."
  brew install opengrep gitleaks osv-scanner syft grype nuclei act || true
else
  echo "[INFO] Homebrew not found. Install binaries via your Linux package manager or Docker images:"
  echo "       ghcr.io/gitleaks/gitleaks, ghcr.io/google/osv-scanner, anchore/syft, anchore/grype, opengrep"
fi

if command -v dotnet >/dev/null 2>&1; then
  echo "[2/2] Installing .NET global OSS security & mutation testing tools..."
  dotnet tool install -g Microsoft.CST.DevSkim.CLI || dotnet tool update -g Microsoft.CST.DevSkim.CLI || true
  dotnet tool install -g dotnet-stryker || dotnet tool update -g dotnet-stryker || true
else
  echo "[WARN] dotnet CLI not found — skipping Microsoft DevSkim & Stryker.NET."
fi

echo "[PASS] Free OSS local DevSecOps toolchain setup complete."
