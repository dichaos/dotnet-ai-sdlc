<#
.SYNOPSIS
    Stage 2: Security & Compliance Gate (SCA, License Audit, Dependency Freshness, SAST, DAST).
#>
[CmdletBinding()]
param(
    [string]$ReportDir = "",
    [switch]$RunDast
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Get-Item -Path (Join-Path $ScriptDir "..\..")).FullName
if (-not $ReportDir) {
    $Today = (Get-Date).ToString("yyyy-MM-dd")
    $ReportDir = Join-Path $RepoRoot "deployments\reports\$Today"
}
New-Item -ItemType Directory -Path $ReportDir -Force | Out-Null

$ConfigPath = Join-Path $RepoRoot "ai-automations\rules\devsecops.config.json"
$Config = @{}
if (Test-Path $ConfigPath) {
    $Config = Get-Content $ConfigPath -Raw | ConvertFrom-Json
}
$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  [Stage 2] Security & Compliance Gate (SCA + License + Deps + SAST + DAST)" -ForegroundColor Cyan
Write-Host "  Report Dir: $ReportDir" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

Write-Host "[1/5] Running NuGet & npm SCA..."
& $PythonExe (Join-Path $ScriptDir "run-sca-scan.py") --repo-root $RepoRoot --output-dir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[2/5] Running Zero-Copyleft License Audit..."
& $PythonExe (Join-Path $ScriptDir "run-license-check.py") --repo-root $RepoRoot --output-dir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$DepScript = Join-Path $RepoRoot "ai-automations\orchestration\check_and_update_dependencies.py"
if (Test-Path $DepScript) {
    Write-Host "[3/5] Running .NET LTS & Dependency Freshness Audit..."
    & $PythonExe $DepScript --repo-root $RepoRoot --output-dir $ReportDir
}

$OssScript = Join-Path $ScriptDir "run-oss-security-tools.py"
if (Test-Path $OssScript) {
    Write-Host "[4/6] Running Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV-Scanner, Syft SBOM, Grype)..."
    & $PythonExe $OssScript --repo-root $RepoRoot --output-dir $ReportDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[5/6] Running SAST (Opengrep / Semgrep)..."
$SastOut = Join-Path $ReportDir "semgrep-report.json"
$SolidRules = Join-Path $RepoRoot "deployments\static-analysis\csharp-solid-rules.yml"
$CustomRules = Join-Path $RepoRoot "ai-automations\rules\custom-architecture.yml"

if (Get-Command opengrep -ErrorAction SilentlyContinue) {
    $argsList = @("scan")
    if (Test-Path $SolidRules) { $argsList += @("--config", $SolidRules) }
    if (Test-Path $CustomRules) { $argsList += @("--config", $CustomRules) }
    $argsList += @("--error", "--json", $RepoRoot)
    & opengrep @argsList | Out-File -Encoding utf8 $SastOut
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    $argsList = @("run", "--rm", "-v", "${RepoRoot}:/src:ro", "semgrep/semgrep", "semgrep", "scan", "--config", "p/owasp-top-ten", "--config", "p/security-audit")
    if (Test-Path $SolidRules) { $argsList += @("--config", "/src/deployments/static-analysis/csharp-solid-rules.yml") }
    if (Test-Path $CustomRules) { $argsList += @("--config", "/src/ai-automations/rules/custom-architecture.yml") }
    $argsList += @("--error", "--json", "/src")
    & docker @argsList | Out-File -Encoding utf8 $SastOut
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    '{"results": [], "skipped": true, "reason": "No SAST binary or Docker available"}' | Out-File -Encoding utf8 $SastOut
}

Write-Host "[5/5] Checking OWASP ZAP OpenAPI DAST..."
$OpenApiUrl = if ($Config.openapi_url) { [string]$Config.openapi_url } else { "http://host.docker.internal:5000/swagger/v1/swagger.json" }
$HealthUrl = if ($Config.health_url) { [string]$Config.health_url } else { "http://localhost:5000/health" }
$DastMode = if ($Config.dast_mode) { [string]$Config.dast_mode } else { "if-running" }
$ApiOnline = $false
try {
    $resp = Invoke-WebRequest -Uri $HealthUrl -TimeoutSec 3 -UseBasicParsing
    if ($resp.StatusCode -eq 200) { $ApiOnline = $true }
} catch {}

if (($RunDast -or $ApiOnline) -and (Get-Command docker -ErrorAction SilentlyContinue)) {
    $zapConf = Join-Path $ScriptDir "zap\zap-baseline.conf"
    if (Test-Path $zapConf) { Copy-Item $zapConf (Join-Path $ReportDir "zap-baseline.conf") -Force }
    & docker run --rm -v "${ReportDir}:/zap/wrk" zaproxy/zap-stable zap-api-scan.py -t $OpenApiUrl -f openapi -c zap-baseline.conf -J zap-report.json
    if ($LASTEXITCODE -notin @(0, 2)) { exit $LASTEXITCODE }
} elseif ($DastMode -eq "required" -and -not $ApiOnline) {
    throw "dast_mode=required in devsecops.config.json, but API is unreachable at $HealthUrl."
} else {
    Write-Host "[INFO] Target API offline at $HealthUrl (dast_mode=$DastMode) - skipping live ZAP DAST." -ForegroundColor Yellow
    '{"site": [], "skipped": true, "reason": "Target API offline"}' | Out-File -Encoding utf8 (Join-Path $ReportDir "zap-report.json")
}

Write-Host "[PASS] Stage 2 Security Checks completed." -ForegroundColor Green
