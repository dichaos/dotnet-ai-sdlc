# Deployment, CI/CD & Grafana/Loki Observability Operations

## 1. Configuring a New Project (`setup-deployment-env`)
Before running remote deployments or Stage 2/4 DAST in a new repository, configure your solution paths, deployment target, and observability endpoints via:
```bash
python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . --discover-only
```
Or paste the prompt in [`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`](prompts/SETUP_DEPLOYMENT_PROMPT.md) into Antigravity.

## 2. Master CI/CD Gate (`deployments/ci-gate.sh` / `ci-gate.ps1`)
All releases execute sequentially across 4 stages:
- **Stage 0 (Pre-Deploy AI Agents)**: Docs Sync (`run-pre-deploy-docs-sync.*`), SRE Observability (`run-pre-deploy-sre-agent.*`), QA Test Pyramid (`run-pre-deploy-qa-engineer.*`).
- **Stage 1 (Static Analysis & Tests)**: `dotnet test` + Coverlet (`>= 90%`), optional Vitest + Oxlint `--deny-warnings`.
- **Stage 2 (Security Checks)**: NuGet/npm SCA (`run-sca-scan.py`), Zero-Copyleft License Check (`run-license-check.py`), Dependency Freshness (`check_and_update_dependencies.py`), Semgrep SAST, OWASP ZAP DAST.
- **Pre-Deploy Gate**: `collate-report.py --fail-on-gate` blocks deployment if any quality/security gate failed.
- **Stage 3 (Deployment)**: Reads `deployments/deploy/deploy.config.json` to run local Docker Compose or remote SSH + Compose rollout and verifies `/health`.

## 3. Local Grafana + Loki + Prometheus Stack
Start the bundled observability stack anytime:
```bash
docker compose -f ai-automations/observability/docker-compose.observability.yml up -d
```
- **Grafana**: `http://localhost:3000` (`admin` / `local-dev-admin`) — pre-provisioned with Prometheus, Loki, and dashboards
- **Prometheus**: `http://localhost:9090`
- **Loki**: `http://localhost:3100`
- **Grafana Alloy (OTLP gRPC/HTTP)**: `localhost:4317` / `localhost:4318`

## 4. Closed-Loop Autonomous SRE (`sre-healer`)
`fetch_telemetry.py` queries Prometheus, Grafana Loki, Grafana Alerts, and PostgreSQL `pg_stat_statements` strictly across `[lastExecutionTimeUtc -> NOW]` with crash-safe checkpoints in `ai-automations/state/` and 6-hour per-signature cooldowns.
