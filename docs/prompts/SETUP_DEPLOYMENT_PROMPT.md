# Setup Prompt for New .NET Projects (Deployment, Cloud Targets, CI Gate, DAST & Observability)

Copy and paste the prompt below into Antigravity after installing `dotnet-ai-sdlc` into any brand-new or existing `.NET` repository so the agent auto-discovers and wires deployment (local Docker, remote SSH, or **GCP / AWS / Azure / Kubernetes / Serverless / custom IaC**), database observability, OpenAPI DAST, Stage-0 runner mode, and **Grafana + Loki + Prometheus + Tempo** in one pass.

---

## Copy-Paste Prompt

```text
Use the `setup-deployment-env` skill (`.agents/skills/setup-deployment-env/SKILL.md`) to inspect this .NET repository and configure my Deployment Environment (including any higher cloud environments), Database Observability Target, OpenAPI DAST + Optional Frontend, Stage-0 AI Runner, and Grafana + Loki + Prometheus + Tempo stack.

1. Run `python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . --discover-only` to auto-detect:
   - `.sln` / `.slnx` and `.csproj` projects (API, Unit, Integration, Architecture, BDD Reqnroll) and optional Frontend SPA (`package.json`)
   - Database observability target (`detected_db_engine`, Postgres container/user/db)
   - API port, `/health` route, and OpenAPI endpoint style (`.NET 8` `/swagger/v1/swagger.json` vs `.NET 9+` `/openapi/v1.json`)
   - Installed Stage-0 AI CLIs (`agy`, `claude`, `codex`, `gemini`) vs `local-rag` fallback
2. Present the detected defaults and ask me using `ask_question` (only for anything needing confirmation):
   - Deployment targets & providers:
     * `local` (Docker Compose)
     * `remote` (SSH VM / VPS with Docker Compose)
     * Higher cloud environments (`staging` / `prod` on GCP Cloud Run or GKE, AWS ECS / App Runner / EKS, Azure Container Apps / AKS, or custom Terraform / Pulumi / Helm command + `post_deploy_health_url`)
   - Confirm DB observability target (`db_engine` and `pg_container`/`pg_user`/`pg_db` for `pg_stat_statements`; do NOT configure deploy-time DB migrations)
   - Confirm API port, `/health` route, `openapi_url`, ZAP `dast_mode` (`if-running` vs `required`), and Frontend checks
   - Confirm `stage0_runner` mode (`auto`, `local-rag`, `agy`, `claude`, `codex`, `gemini`, or custom command)
3. Apply everything deterministically via `python3 ai-automations/orchestration/setup_deployment_env.py --write ...`, updating `ai-automations/rules/devsecops.config.json`, `deployments/deploy/deploy.config.json` (including any `environments.<staging|prod>` cloud providers), and `ai-automations/observability/prometheus.yml`.
4. Verify Grafana (`:3000`), Loki (`:3100`), Prometheus (`:9090`), Tempo (`:3200`), and `.NET` structured logging/OTLP wiring (`LokiLoggerConfigurationExtensions.cs` or `OpenTelemetryExtensions.cs`).
5. Run `bash deployments/ci-gate.sh --skip-deploy --with-pre-agents` and present `deployments/reports/latest-release.html` along with any remaining cloud/host auth steps (IAM/OIDC, `gcloud`/`aws`/`az` login, SSH keys).
```
