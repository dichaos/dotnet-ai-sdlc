<#
.SYNOPSIS
    Generalized Stage 3 Deployment Runner (Local Compose, Remote SSH, or Pluggable Cloud/Higher-Env Provider).
#>
[CmdletBinding()]
param(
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
$EnvCfg = $null
if ($Cfg.environments -and $Cfg.environments.PSObject.Properties.Name -contains $EffTarget) {
    $EnvCfg = $Cfg.environments.$EffTarget
}

function Get-Field([string]$Name, [string]$DefaultVal = "") {
    if ($EnvCfg -and $EnvCfg.PSObject.Properties.Name -contains $Name -and $EnvCfg.$Name) {
        return [string]$EnvCfg.$Name
    }
    if ($Cfg.PSObject.Properties.Name -contains $Name -and $Cfg.$Name) {
        return [string]$Cfg.$Name
    }
    return $DefaultVal
}

$Provider = Get-Field "deploy_provider" ""
$DeployCmd = Get-Field "deploy_command" ""
$PostHealthUrl = Get-Field "post_deploy_health_url" ""
$ComposeRel = Get-Field "compose_file" "docker-compose.yml"
$ObsComposeRel = Get-Field "observability_compose_file" "ai-automations\observability\docker-compose.observability.yml"
$HealthUrl = Get-Field "health_url" "http://localhost:5000/health"
$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

if (-not $Provider -or ($EffTarget -eq "remote" -and $Provider -eq "docker-compose-local")) {
    if ($EffTarget -eq "local") { $Provider = "docker-compose-local" }
    elseif ($DeployCmd) { $Provider = "custom-command" }
    else { $Provider = "docker-compose-ssh" }
}

Write-Host "===========================================================================" -ForegroundColor Cyan
Write-Host "  [Stage 3] Deploying target='$EffTarget' provider='$Provider'" -ForegroundColor Cyan
Write-Host "===========================================================================" -ForegroundColor Cyan

if ($EffTarget -eq "local" -and $Provider -eq "docker-compose-local") {
    $AppStarted = $false
    $ComposeFull = Join-Path $RepoRoot $ComposeRel
    if (Test-Path $ComposeFull) {
        docker compose -f $ComposeFull up -d --build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $AppStarted = $true
    } else {
        Write-Host "[WARN] Application compose file '$ComposeRel' not found." -ForegroundColor Yellow
    }

    $ObsFull = Join-Path $RepoRoot $ObsComposeRel
    if (Test-Path $ObsFull) {
        docker compose -f $ObsFull up -d
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if ($AppStarted -and $HealthUrl) {
        for ($i = 0; $i -lt 15; $i++) {
            try {
                $r = Invoke-WebRequest -Uri $HealthUrl -TimeoutSec 3 -UseBasicParsing
                if ($r.StatusCode -eq 200) {
                    Write-Host "[PASS] Healthcheck succeeded ($HealthUrl)." -ForegroundColor Green
                    exit 0
                }
            } catch {}
            Start-Sleep -Seconds 2
        }
        throw "Local deployment healthcheck did not return 200 within 30s at $HealthUrl."
    }
    exit 0
}

# Pluggable Cloud / Higher-Environment Provider (GCP, AWS, Azure, K8s/Helm, Terraform/Pulumi, Custom)
if ($Provider -ne "docker-compose-ssh" -or $DeployCmd) {
    if (-not $DeployCmd) {
        throw "Higher-environment provider '$Provider' (target='$EffTarget') requires 'deploy_command' in $ConfigPath. Run setup-deployment-env or see docs/CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md."
    }
    Push-Location $RepoRoot
    try {
        $env:DEPLOY_TARGET = $EffTarget
        $env:DEPLOY_PROVIDER = $Provider
        $env:PROJECT_NAME = Get-Field "project_name" "DotNetApp"
        $global:LASTEXITCODE = 0
        Invoke-Expression $DeployCmd
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
    if ($PostHealthUrl) {
        for ($i = 0; $i -lt 20; $i++) {
            try {
                $r = Invoke-WebRequest -Uri $PostHealthUrl -TimeoutSec 5 -UseBasicParsing
                if ($r.StatusCode -eq 200) {
                    Write-Host "[PASS] Higher-environment healthcheck succeeded ($PostHealthUrl)." -ForegroundColor Green
                    exit 0
                }
            } catch {}
            Start-Sleep -Seconds 3
        }
        throw "Higher-environment healthcheck timed out at $PostHealthUrl."
    }
    Write-Host "[PASS] Higher-environment deployment ($EffTarget / $Provider) finished cleanly." -ForegroundColor Green
    exit 0
}

$TargetHost = Get-Field "target_host" ""
$SshUser = Get-Field "ssh_user" ""
$RemotePath = Get-Field "remote_path" ""
$SshPort = Get-Field "ssh_port" "22"

if (-not $TargetHost -or $TargetHost -eq "localhost" -or -not $SshUser -or -not $RemotePath) {
    throw "Remote SSH deployment requires target_host, ssh_user, and remote_path in deploy.config.json. Run setup-deployment-env first."
}

& $PythonExe (Join-Path $ScriptDir "generate-production-config.py") --deploy-config $ConfigPath --output (Join-Path $ScriptDir "production-config.json")

$Archive = Join-Path $env:TEMP "deploy-bundle.tar.gz"
tar -czf $Archive --exclude=".git" --exclude=".env" --exclude=".env.*" --exclude=".venv" --exclude="venv" --exclude=".agents" --exclude="ai-automations/state" --exclude="node_modules" --exclude="bin" --exclude="obj" --exclude="deployments/reports" -C $RepoRoot .
ssh -p $SshPort -o BatchMode=yes -o StrictHostKeyChecking=accept-new "$SshUser@$TargetHost" "mkdir -p '$RemotePath'"
scp -P $SshPort -o BatchMode=yes -o StrictHostKeyChecking=accept-new $Archive "$SshUser@$TargetHost`:$RemotePath/deploy-bundle.tar.gz"
Remove-Item $Archive -Force -ErrorAction SilentlyContinue

ssh -p $SshPort -o BatchMode=yes -o StrictHostKeyChecking=accept-new "$SshUser@$TargetHost" `
    "cd '$RemotePath' && tar -xzf deploy-bundle.tar.gz && rm -f deploy-bundle.tar.gz && REMOTE_PATH='$RemotePath' COMPOSE_FILE='$ComposeRel' HEALTH_URL='$HealthUrl' bash deployments/deploy/remote-deploy.sh"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
