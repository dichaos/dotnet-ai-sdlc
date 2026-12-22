<#
.SYNOPSIS
    Thin Windows PowerShell wrapper delegating to the unified cross-platform Master CI Gate (`deployments/ci_gate.py`).
#>
[CmdletBinding()]
param(
    [string]$Target = "local",
    [switch]$SkipDeploy,
    [switch]$WithPreAgents,
    [switch]$OpenReport
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }

$gateArgs = @((Join-Path $ScriptDir "ci_gate.py"), "--target", $Target)
if ($SkipDeploy) { $gateArgs += "--skip-deploy" }
if ($WithPreAgents) { $gateArgs += "--with-pre-agents" }
if ($OpenReport) { $gateArgs += "--open-report" }

& $PythonExe @gateArgs
exit $LASTEXITCODE
