<#
.SYNOPSIS
    Installs 100% Free Local Open-Source DevSecOps & CI Tools for .NET (Windows).
#>
$ErrorActionPreference = "Continue"
Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  Installing 100% Free Open-Source .NET DevSecOps & Local CI Tools" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

if (Get-Command winget -ErrorAction SilentlyContinue) {
    winget install Gitleaks.Gitleaks
    winget install Google.OSVScanner
    winget install Anchore.Syft
    winget install Anchore.Grype
    winget install nektos.act
} elseif (Get-Command choco -ErrorAction SilentlyContinue) {
    choco install gitleaks syft grype act-cli -y
}

if (Get-Command dotnet -ErrorAction SilentlyContinue) {
    dotnet tool install -g Microsoft.CST.DevSkim.CLI
    dotnet tool install -g dotnet-stryker
}

Write-Host "[PASS] OSS toolchain bootstrap finished. Enable Docker fallbacks in devsecops.config.json if offline." -ForegroundColor Green
