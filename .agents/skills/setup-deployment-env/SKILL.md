---
name: setup-deployment-env
description: >-
  Inspects a new or existing .NET project repository and configures all
  project-specific AI-SDLC pipeline, Grafana/Loki/Prometheus observability,
  database telemetry targets, OpenAPI DAST + optional frontend SPA settings,
  Stage-0 AI runner selection, and local/remote deployment config cleanly in
  devsecops.config.json, deployments/deploy/deploy.config.json, and monitoring
  files. Activate whenever setting up deployment or CI/CD in a new project.
---

# Setup Deployment, Security & Observability Environment (`setup-deployment-env`)

Use this skill when bootstrapping the `.NET` AI-SDLC Starter Kit in a **brand-new or existing `.NET` project** so deployment, **Grafana + Loki + Prometheus** telemetry, OpenAPI DAST, DB query monitoring, and Stage-0 automation work automatically without manual script edits.

## What Is Auto-Discovered vs. Configured Here

| Component | Status | How Step 3 Configures It |
| :--- | :--- | :--- |
| **Tree-Sitter AST, Hybrid RAG, Test Pyramid Gate, Coverage, License Check, Dependency Check** | Portable | Auto-discovers `*.sln`/`*.slnx`, `*.csproj`, `package.json`, `devsecops.config.json` |
| **`deployments/deploy/deploy.*` & `remote-deploy.sh` & `generate-production-config.py`** | **Host / Cloud-Specific** | Configured in `deploy.config.json` (`local` Compose, `remote` SSH VM, or pluggable `environments.<name>` for GCP Cloud Run/GKE, AWS ECS/EKS/App Runner, Azure Container Apps/AKS, or custom Terraform/Pulumi/Helm commands) |
| **Database Telemetry Target (`pg_container`, `db_engine`, `pg_user`, `pg_db`)** | **Project-Specific** | Auto-detected from `.csproj` (`Npgsql`/`SqlServer`/`Sqlite`), Compose YAML, and `docker ps`; no deploy-time migrations needed |
| **OpenAPI DAST, `/health` & Frontend SPA (`openapi_url`, `dast_mode`, `frontend_path`)** | **Project-Specific** | Auto-detected from `Program.cs` (`.NET 8` `/swagger/v1/swagger.json` vs `.NET 9+` `/openapi/v1.json`), `launchSettings.json`, and `package.json` |
| **Stage-0 Pre-Deploy AI Runner (`stage0_runner`)** | **Machine-Specific** | Auto-probes PATH for `agy`, `claude`, `codex`, `gemini` and persists choice (`auto` / `local-rag` / CLI / `custom`) into `devsecops.config.json` |

## Execution Procedure

1. **Run Full Deterministic Auto-Discovery First**
   ```bash
   python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . --discover-only
   ```
   Inspect the emitted JSON:
   - Solution & `.NET` test tier projects (`api`, `unit`, `integration`, `architecture`, `bdd`)
   - Frontend SPA (`primary_frontend_dir`, `frontend_enabled`)
   - OpenAPI & port detection (`detected_api_port`, `detected_health_path`, `detected_openapi_path`)
   - Database observability (`detected_db_engine`, `detected_pg_container`, `detected_pg_user`, `detected_pg_db`)
   - Available AI CLIs (`detected_ai_clis`, `recommended_stage0_mode`)

2. **Confirm Project-Specific Decisions with the User (Use `ask_question`)**
   Present detected defaults and ask only for overrides:
   - **Deployment Target & Cloud Provider**:
     - `local` (`docker-compose-local`)
     - `remote` (`docker-compose-ssh`: SSH host IP/DNS, port, user, remote directory)
     - **Higher Cloud / Cluster Environment** (`staging` / `prod` / `cloud` using `gcp-cloud-run`, `aws-ecs`, `azure-container-apps`, `kubernetes-helm`, or `custom-command` with exact `deploy_command` + optional `post_deploy_health_url` — see `docs/CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md`)
   - **Database Telemetry (`pg_stat_statements`)**: confirm detected `db_engine` (`postgres` | `sqlserver` | `sqlite` | `none`) and Docker container/user/db (no migration commands needed)
   - **OpenAPI DAST & Frontend**: confirm detected `api_port`, `/health` path, `openapi_url` (`/swagger/v1/swagger.json` vs `/openapi/v1.json`), `dast_mode` (`if-running` vs `required`), and `frontend_enabled`
   - **Stage-0 Pre-Deploy Runner**: choose `auto` (use detected CLI or fallback), `local-rag` (100% offline/deterministic `codebase-rag`), `agy`, `claude`, `codex`, `gemini`, or `custom` shell command

3. **Apply Configuration Deterministically**
   Run `setup_deployment_env.py --write` with the confirmed flags:
   ```bash
   python3 ai-automations/orchestration/setup_deployment_env.py \
     --repo-root . \
     --project-name "<ProjectName>" \
     --deploy-target "<local|remote|staging|prod>" \
     --deploy-provider "<docker-compose-local|docker-compose-ssh|gcp-cloud-run|aws-ecs|azure-container-apps|kubernetes-helm|custom-command>" \
     --deploy-command "<optional cloud/Helm/Terraform deploy command>" \
     --post-deploy-health-url "<optional https://api.example.com/health>" \
     --env-name "<optional named environment key e.g. staging or prod>" \
     --target-host "<host-or-localhost>" \
     --ssh-port "<port>" \
     --ssh-user "<user>" \
     --remote-path "<remote-dir>" \
     --api-port "<5000>" \
     --health-path "</health>" \
     --openapi-url "<http://host.docker.internal:5000/swagger/v1/swagger.json>" \
     --dast-mode "<if-running|required>" \
     --db-engine "<postgres|sqlserver|sqlite|none>" \
     --pg-container "<postgres>" \
     --pg-user "<postgres>" \
     --pg-db "<appdb>" \
     --stage0-mode "<auto|local-rag|agy|claude|codex|gemini|custom>" \
     --write
   ```

4. **Wire Always-On Grafana + Loki + Prometheus**
   - Register `LokiLoggerConfigurationExtensions.AddPlatformLokiLogging(...)` OR OpenTelemetry OTLP -> Grafana Alloy (`http://localhost:4317`) in the `.NET` API `Program.cs`.
   - Confirm `prometheus.yml` scrapes `host.docker.internal:<api_port>`.

5. **Verify End-to-End Dry Run**
   ```bash
   bash deployments/ci-gate.sh --skip-deploy
   ```
   Confirm `deployments/reports/latest-release.html` evaluates to `Release Gate: PASSED`.
