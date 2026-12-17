<#
.SYNOPSIS
    Generalized Stage 3 Deployment Runner (Local Docker Compose OR Configured Remote SSH Host).
#>
[CmdletBinding()]
param(
    [ValidateSet("", "local", "remote")]
    [string]$Target = ""
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Get-Item -Path (Join-Path $ScriptDir "..\..")).FullName
$ConfigPath = Join-Path $ScriptDir "deploy.config.json"

if (-not (Test-Path $ConfigPath)) {
    throw "Missing $ConfigPath. Run setup-deployment-env skill or setup_deployment_env.py first."
}
$Cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
$EffTarget = if ($Target) { $Target } else { [string]$Cfg.deploy_target }
$ComposeRel = if ($Cfg.compose_file) { [string]$Cfg.compose_file } else { "docker-compose.yml" }
$ObsComposeRel = if ($Cfg.observability_compose_file) { [string]$Cfg.observability_compose_file } else { "ai-automations\observability\docker-compose.observability.yml" }
$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  [Stage 3] Deploying ($EffTarget) using deploy.config.json" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

if ($EffTarget -eq "local") {
    $ComposeFull = Join-Path $RepoRoot $ComposeRel
    if (Test-Path $ComposeFull) {
        docker compose -f $ComposeFull up -d --build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        Write-Host "[WARN] Application compose file '$ComposeRel' not found." -ForegroundColor Yellow
    }

    $ObsFull = Join-Path $RepoRoot $ObsComposeRel
    if (Test-Path $ObsFull) {
        docker compose -f $ObsFull up -d
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    exit 0
}

if (-not $Cfg.target_host -or $Cfg.target_host -eq "localhost" -or -not $Cfg.ssh_user -or -not $Cfg.remote_path) {
    throw "Remote deployment requires target_host, ssh_user, and remote_path in deploy.config.json. Run setup-deployment-env first."
}

& $PythonExe (Join-Path $ScriptDir "generate-production-config.py") --deploy-config $ConfigPath --output (Join-Path $ScriptDir "production-config.json")

$Archive = Join-Path $env:TEMP "deploy-bundle.tar.gz"
tar -czf $Archive --exclude=".git" --exclude="node_modules" --exclude="bin" --exclude="obj" --exclude="deployments/reports" -C $RepoRoot .
ssh -p $Cfg.ssh_port "$($Cfg.ssh_user)@$($Cfg.target_host)" "mkdir -p '$($Cfg.remote_path)'"
scp -P $Cfg.ssh_port $Archive "$($Cfg.ssh_user)@$($Cfg.target_host):$($Cfg.remote_path)/deploy-bundle.tar.gz"
Remove-Item $Archive -Force -ErrorAction SilentlyContinue

ssh -p $Cfg.ssh_port "$($Cfg.ssh_user)@$($Cfg.target_host)" `
    "cd '$($Cfg.remote_path)' && tar -xzf deploy-bundle.tar.gz && rm -f deploy-bundle.tar.gz && REMOTE_PATH='$($Cfg.remote_path)' COMPOSE_FILE='$ComposeRel' HEALTH_URL='$($Cfg.health_url)' bash deployments/deploy/remote-deploy.sh"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
