[CmdletBinding()]
param([string]$Target = "local", [string]$ReportDir = "")
$ErrorActionPreference = "Stop"
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Get-Item (Join-Path $ScriptRoot "..\..")).FullName
if (-not $ReportDir) { $ReportDir = Join-Path $RepoRoot "deployments\reports\$(Get-Date -Format yyyy-MM-dd)" }
New-Item -ItemType Directory -Path $ReportDir -Force | Out-Null
$Prompt = Join-Path $ReportDir "pre-deploy-docs-sync-prompt.md"
$Report = Join-Path $ReportDir "pre-deploy-docs-sync-report.md"
$Py = if (Get-Command python3 -ErrorAction SilentlyContinue) { "python3" } else { "python" }
& $Py (Join-Path $ScriptRoot "prepare_docs_sync_prompt.py") --repo-root $RepoRoot --target $Target --output $Prompt
& $Py (Join-Path $ScriptRoot "run_antigravity_stage0_agent.py") --repo-root $RepoRoot --role docs --prompt-file $Prompt --report-file $Report --dispatch
