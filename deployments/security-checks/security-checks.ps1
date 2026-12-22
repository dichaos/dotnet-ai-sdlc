<#
.SYNOPSIS
    Stage 2: Security & Compliance Gate (SCA, OSS/SBOM, Transitive License Audit, Deps, SAST, DAST).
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
$StrictCi = ($env:AI_SDLC_STRICT_CI -eq "true" -or $env:AI_SDLC_STRICT_CI -eq "1")
$SemgrepImage = "semgrep/semgrep:1.189.0"
$ZapImage = "ghcr.io/zaproxy/zaproxy:2.16.1"

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, [System.Text.UTF8Encoding]::new($false))
}

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  [Stage 2] Security & Compliance Gate (SCA + OSS/SBOM + License + Deps + SAST + DAST)" -ForegroundColor Cyan
Write-Host "  Report Dir: $ReportDir" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

Write-Host "[1/6] Running NuGet & npm SCA..."
& $PythonExe (Join-Path $ScriptDir "run-sca-scan.py") --repo-root $RepoRoot --output-dir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$OssScript = Join-Path $ScriptDir "run-oss-security-tools.py"
if (Test-Path $OssScript) {
    Write-Host "[2/6] Running Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV-Scanner, Syft SBOM, Grype)..."
    $ossArgs = @("--repo-root", $RepoRoot, "--output-dir", $ReportDir)
    if ($StrictCi) { $ossArgs += @("--strict-ci", "--use-docker") }
    & $PythonExe $OssScript @ossArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[3/6] Running Transitive Zero-Copyleft License Audit (NuGet + npm + CycloneDX SBOM)..."
& $PythonExe (Join-Path $ScriptDir "run-license-check.py") --repo-root $RepoRoot --output-dir $ReportDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$DepScript = Join-Path $RepoRoot "ai-automations\orchestration\check_and_update_dependencies.py"
if (Test-Path $DepScript) {
    Write-Host "[4/6] Running .NET LTS & Dependency Freshness Audit..."
    & $PythonExe $DepScript --repo-root $RepoRoot --output-dir $ReportDir
    # Non-blocking advisory audit (matches security-checks.sh)
}

$OpenApiDiffScript = Join-Path $ScriptDir "run-openapi-diff.py"
if (Test-Path $OpenApiDiffScript) {
    Write-Host "[4b/6] Running OpenAPI Breaking-Change Contract Gate (if baseline exists)..."
    & $PythonExe $OpenApiDiffScript --repo-root $RepoRoot --output-dir $ReportDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[5/6] Running SAST (Semgrep / Pinned Docker / Opengrep with OWASP + SOLID + Architecture Rules)..."
$SastOut = Join-Path $ReportDir "semgrep-report.json"
$SolidRules = Join-Path $RepoRoot "deployments\static-analysis\csharp-solid-rules.yml"
$CustomRules = Join-Path $RepoRoot "ai-automations\rules\custom-architecture.yml"
$CommunityRules = Join-Path $RepoRoot "ai-automations\rules\community"

if (Get-Command semgrep -ErrorAction SilentlyContinue) {
    $argsList = @("scan", "--config", "p/owasp-top-ten", "--config", "p/security-audit")
    if (Test-Path $SolidRules) { $argsList += @("--config", $SolidRules) }
    if (Test-Path $CustomRules) { $argsList += @("--config", $CustomRules) }
    $argsList += @("--error", "--json", $RepoRoot)
    $rawOut = (& semgrep @argsList) -join "`n"
    Write-Utf8NoBom $SastOut $rawOut
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    $argsList = @("run", "--rm", "-v", "${RepoRoot}:/src:ro", $SemgrepImage, "semgrep", "scan", "--config", "p/owasp-top-ten", "--config", "p/security-audit")
    if (Test-Path $SolidRules) { $argsList += @("--config", "/src/deployments/static-analysis/csharp-solid-rules.yml") }
    if (Test-Path $CustomRules) { $argsList += @("--config", "/src/ai-automations/rules/custom-architecture.yml") }
    $argsList += @("--error", "--json", "/src")
    $rawOut = (& docker @argsList) -join "`n"
    Write-Utf8NoBom $SastOut $rawOut
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif (Get-Command opengrep -ErrorAction SilentlyContinue) {
    $argsList = @("scan")
    if (Test-Path $CommunityRules) { $argsList += @("--config", $CommunityRules) }
    if (Test-Path $SolidRules) { $argsList += @("--config", $SolidRules) }
    if (Test-Path $CustomRules) { $argsList += @("--config", $CustomRules) }
    $argsList += @("--error", "--json", $RepoRoot)
    $rawOut = (& opengrep @argsList) -join "`n"
    Write-Utf8NoBom $SastOut $rawOut
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    if ($StrictCi) {
        throw "Strict CI mode requires semgrep, Docker, or opengrep for SAST."
    }
    Write-Utf8NoBom $SastOut '{"results": [], "skipped": true, "reason": "No SAST binary or Docker available"}'
}

Write-Host "[6/6] Checking OWASP ZAP OpenAPI DAST..."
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
    $zapArgs = @("run", "--rm", "-v", "${ReportDir}:/zap/wrk", $ZapImage, "zap-api-scan.py", "-t", $OpenApiUrl, "-f", "openapi", "-c", "zap-baseline.conf", "-J", "zap-report.json")
    if ($env:ZAP_AUTH_HEADER_VALUE) {
        $zapHdr = if ($env:ZAP_AUTH_HEADER_NAME) { $env:ZAP_AUTH_HEADER_NAME } else { "Authorization" }
        $zapArgs += @("-z", "-config replacer.full_list(0).description=auth -config replacer.full_list(0).enabled=true -config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstr=$zapHdr -config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement=$($env:ZAP_AUTH_HEADER_VALUE)")
    }
    & docker @zapArgs
    if ($LASTEXITCODE -notin @(0, 2)) { exit $LASTEXITCODE }
} elseif ($DastMode -eq "required" -and -not $ApiOnline) {
    throw "dast_mode=required in devsecops.config.json, but API is unreachable at $HealthUrl."
} else {
    Write-Host "[INFO] Target API offline at $HealthUrl (dast_mode=$DastMode) - skipping live ZAP DAST." -ForegroundColor Yellow
    Write-Utf8NoBom (Join-Path $ReportDir "zap-report.json") '{"site": [], "skipped": true, "reason": "Target API offline"}'
}

Write-Host "[PASS] Stage 2 Security Checks completed." -ForegroundColor Green
