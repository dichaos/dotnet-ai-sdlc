---
name: deploy-via-ci-gate
description: >-
  Mandatory procedure for deploying the .NET platform to remote or local
  environments. Enforces that all deployments must run strictly through the
  master CI gate runner (deployments/ci-gate.sh or deployments/ci-gate.ps1).
  Never call deploy.sh or deploy.ps1 directly.
---

# Deploy via CI Gate Runner

## Policy & Mandate

> [!IMPORTANT]
> **All deployments MUST be orchestrated exclusively via the Master CI Gate runner**:
> - Linux / macOS: `deployments/ci-gate.sh`
> - Windows / PowerShell: `deployments/ci-gate.ps1`
>
> **Direct invocation of `deployments/deploy/deploy.sh` or `deployments/deploy/deploy.ps1` is strictly prohibited.**

If you haven't configured your target host, SSH settings, Docker Compose file, or OpenAPI URL in this project yet, run the **`setup-deployment-env`** skill first (`.agents/skills/setup-deployment-env/SKILL.md`).

---

## Architecture of the Master CI Gate

```mermaid
flowchart TD
    A["Stage 0: Pre-Deploy AI Agents<br/>(Docs Sync, SRE Grafana/Loki/Prom, QA Pyramid)"] --> B["Stage 1: Static Analysis & Tests<br/>(dotnet test + Coverlet >=90%, Vitest/Oxlint if web exists)"]
    B --> C["Stage 2: Security Scans<br/>(Dependency SCA, Zero-Copyleft License, Semgrep SAST, OWASP ZAP DAST)"]
    C --> D["Pre-Deploy Gate: collate-report.py --fail-on-gate"]
    D --> E["Stage 3: Automated Deployment<br/>(Local or Remote SSH/Container Rollout + Health Check)"]
    E --> F["Post-Deploy: Open Unified HTML Release Report"]
```

---

## Standard Execution Commands

### Dry Run (Execute All Quality & Security Gates Without Deploying + Generate HTML Report)
```bash
bash deployments/ci-gate.sh --skip-deploy
```
```powershell
powershell -ExecutionPolicy Bypass -File "deployments/ci-gate.ps1" -SkipDeploy
```

### Local Docker Stack Deployment
```bash
bash deployments/ci-gate.sh --deploy-target local
```
```powershell
powershell -ExecutionPolicy Bypass -File "deployments/ci-gate.ps1" -DeployTarget local
```

### Remote Deployment (Zero Skips Allowed)
```bash
bash deployments/ci-gate.sh --deploy-target remote
```
```powershell
powershell -ExecutionPolicy Bypass -File "deployments/ci-gate.ps1" -DeployTarget remote
```

---

## Verifying Deployment Success
1. Confirm terminal ends with `ALL STAGES COMPLETED SUCCESSFULLY!`.
2. Inspect the generated unified HTML release report:
   - `deployments/reports/latest-release.html`
   - `deployments/reports/<YYYY-MM-DD>/release-report.html`
