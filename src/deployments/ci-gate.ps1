<#
.SYNOPSIS
    Master CI Gate Runner for .NET AI-SDLC Projects (Windows PowerShell).
#>
[CmdletBinding()]
param(
    [ValidateSet("local", "remote")]
    [string]$Target = "local",
    [switch]$SkipDeploy,
    [switch]$WithPreAgents,
    [switch]$OpenReport
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Get-Item -Path (Join-Path $ScriptDir "..")).FullName
$Today = (Get-Date).ToString("yyyy-MM-dd")
$ReportDir = Join-Path $RepoRoot "deployments\reports\$Today"
$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

New-Item -ItemType Directory -Path $ReportDir -Force | Out-Null

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  Master CI Quality & Security Gate (.NET AI-SDLC)" -ForegroundColor Cyan
Write-Host "  Target : $Target (SkipDeploy=$SkipDeploy)" -ForegroundColor Cyan
Write-Host "  Report : $ReportDir" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

if ($WithPreAgents) {
    foreach ($script in @("run-pre-deploy-docs-sync.ps1", "run-pre-deploy-sre-agent.ps1", "run-pre-deploy-qa-engineer.ps1")) {
        $p = Join-Path $RepoRoot "ai-automations\scripts\$script"
        if (Test-Path $p) {
            & $p -Target $Target -ReportDir $ReportDir
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    }
}

& (Join-Path $ScriptDir "reports\cleanup-reports.ps1") -KeepDays 10
& (Join-Path $ScriptDir "static-analysis\static-analysis.ps1") -ReportDir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& (Join-Path $ScriptDir "security-checks\security-checks.ps1") -ReportDir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$collateArgs = @("--repo-root", $RepoRoot, "--report-dir", $ReportDir, "--fail-on-gate")
if ($OpenReport) { $collateArgs += "--open" }
& $PythonExe (Join-Path $ScriptDir "reports\collate-report.py") @collateArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($SkipDeploy) {
    Write-Host "[PASS] CI Gate dry-run completed (-SkipDeploy)." -ForegroundColor Green
    exit 0
}

& (Join-Path $ScriptDir "deploy\deploy.ps1") -Target $Target
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[PASS] Full CI Gate + Deployment ($Target) completed." -ForegroundColor Green
