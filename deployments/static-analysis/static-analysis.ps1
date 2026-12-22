<#
.SYNOPSIS
    Stage 1: .NET Static Analysis, Zero-Warning Build, Test Pyramid & Cobertura Coverage Gate.
#>
[CmdletBinding()]
param(
    [string]$ReportDir = ""
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Get-Item -Path (Join-Path $ScriptDir "..\..")).FullName
if (-not $ReportDir) {
    $Today = (Get-Date).ToString("yyyy-MM-dd")
    $ReportDir = Join-Path $RepoRoot "deployments\reports\$Today"
}
New-Item -ItemType Directory -Path (Join-Path $ReportDir "coverage") -Force | Out-Null

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, [System.Text.UTF8Encoding]::new($false))
}

$ConfigPath = Join-Path $RepoRoot "ai-automations\rules\devsecops.config.json"
$Config = @{}
if (Test-Path $ConfigPath) {
    $Config = Get-Content $ConfigPath -Raw | ConvertFrom-Json
}

$SlnRel = if ($Config.solution_path) { [string]$Config.solution_path } else { "" }
if (-not $SlnRel) {
    $foundSln = Get-ChildItem -Path $RepoRoot -Recurse -Depth 3 -Include *.sln, *.slnx -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($foundSln) {
        $SlnRel = $foundSln.FullName.Substring($RepoRoot.Length + 1)
    }
}

$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  [Stage 1] Static Analysis, Zero-Warning Build & Test Pyramid" -ForegroundColor Cyan
Write-Host "  Report Dir: $ReportDir" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

if ($SlnRel -and (Test-Path (Join-Path $RepoRoot $SlnRel))) {
    $SlnFull = Join-Path $RepoRoot $SlnRel
    Write-Host "[1/4] Building .NET solution ($SlnRel) with zero warnings..."
    dotnet restore $SlnFull --nologo
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    dotnet build $SlnFull --no-restore --configuration Release --nologo -p:TreatWarningsAsErrors=true
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "[2/4] Running full .NET test suite + XPlat Code Coverage..."
    dotnet test $SlnFull `
        --no-build `
        --configuration Release `
        --nologo `
        --collect:"XPlat Code Coverage" `
        --settings (Join-Path $ScriptDir "coverlet.runsettings") `
        --blame-hang-timeout 60s `
        --results-directory (Join-Path $ReportDir "coverage") `
        --logger "trx;LogFilePrefix=test-results"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "[3/4] Enforcing per-assembly Cobertura line & branch coverage gate..."
    & $PythonExe (Join-Path $ScriptDir "check-coverage.py") `
        --search-dir (Join-Path $ReportDir "coverage") `
        --output (Join-Path $ReportDir "coverage-summary.json") `
        --config $ConfigPath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[WARN] No .sln/.slnx found - skipping .NET static analysis." -ForegroundColor Yellow
}

$WebRel = if ($Config.frontend_path) { [string]$Config.frontend_path } else { "" }
$WebEnabled = if ($null -ne $Config.frontend_enabled) { [bool]$Config.frontend_enabled } else { $true }
if ($WebEnabled -and $WebRel -and (Test-Path (Join-Path $RepoRoot "$WebRel\package.json"))) {
    Write-Host "[4/4] Running Frontend Oxlint (--deny-warnings) & tests in $WebRel..."
    Push-Location (Join-Path $RepoRoot $WebRel)
    try {
        $oxOut = (& npx oxlint -c (Join-Path $ScriptDir ".oxlintrc.json") --deny-warnings --format json .) -join "`n"
        Write-Utf8NoBom (Join-Path $ReportDir "oxlint-report.json") $oxOut
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm run test -- --run --reporter=json --outputFile=(Join-Path $ReportDir "vitest-results.json")
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
}

$StrykerScript = Join-Path $ScriptDir "run-stryker.py"
if (Test-Path $StrykerScript) {
    $StrykerEnabled = $false
    $StrykerMin = 80
    $StrykerSince = ""
    if ($Config.oss_tools) {
        if ($null -ne $Config.oss_tools.enable_stryker_mutation) { $StrykerEnabled = [bool]$Config.oss_tools.enable_stryker_mutation }
        if ($Config.oss_tools.stryker_threshold_break) { $StrykerMin = $Config.oss_tools.stryker_threshold_break }
        if ($Config.oss_tools.stryker_since_branch) { $StrykerSince = [string]$Config.oss_tools.stryker_since_branch }
    }
    $sArgs = @("--repo-root", $RepoRoot, "--output-dir", $ReportDir, "--min-score", $StrykerMin)
    if ($StrykerEnabled) { $sArgs += "--enabled" }
    if ($StrykerSince) { $sArgs += @("--since", $StrykerSince) }
    & $PythonExe $StrykerScript @sArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$PyTestsDir = Join-Path $RepoRoot "ai-automations\tests"
if (Test-Path $PyTestsDir) {
    Write-Host "[INFO] Running AI-Automations Python tests..."
    & $PythonExe (Join-Path $ScriptDir "run-python-tests.py") `
        --tests-dir $PyTestsDir `
        --output (Join-Path $ReportDir "unittest-results.json")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[PASS] Stage 1 Static Analysis & Testing Pyramid passed." -ForegroundColor Green
