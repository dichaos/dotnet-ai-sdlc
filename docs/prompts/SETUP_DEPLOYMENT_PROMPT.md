# Setup Prompt for New .NET Projects (Deployment, CI Gate, DAST, Stage-0 Runner & Grafana/Loki)

Copy and paste the prompt below into Antigravity after installing `IndieBuilder-AI-SDLC` into any brand-new or existing `.NET` repository so the agent auto-discovers and wires deployment, database observability, OpenAPI DAST, Stage-0 runner mode, and Grafana + Loki + Prometheus in one pass.

---

## Copy-Paste Prompt

```text
Use the `setup-deployment-env` skill (`.agents/skills/setup-deployment-env/SKILL.md`) to inspect this .NET repository and configure my Deployment Environment, Database Observability Target, OpenAPI DAST + Optional Frontend, Stage-0 AI Runner, and Grafana + Loki + Prometheus stack.

1. Run `python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . --discover-only` to auto-detect:
   - `.sln` / `.slnx` and `.csproj` projects (API, Unit, Integration, Architecture, BDD Reqnroll) and optional Frontend SPA (`package.json`)
   - Database observability target (`detected_db_engine`, Postgres container/user/db from `.csproj`, Compose YAML, and `docker ps`)
   - API port, `/health` route, and OpenAPI endpoint style (`.NET 8` `/swagger/v1/swagger.json` vs `.NET 9+` `/openapi/v1.json`)
   - Installed Stage-0 AI CLIs (`agy`, `claude`, `codex`, `gemini`) vs `local-rag` fallback
2. Present the detected defaults and ask me using `ask_question` (only for anything needing confirmation):
   - Deployment mode: `local` (Docker Compose only) vs `remote` (SSH host/IP, SSH port, SSH user, remote directory path, web/API ports)
   - Confirm DB observability target (`db_engine` and `pg_container`/`pg_user`/`pg_db` for `pg_stat_statements`; do NOT configure deploy-time DB migrations)
   - Confirm API port, `/health` route, `openapi_url`, and ZAP `dast_mode` (`if-running` vs `required`), plus whether Frontend checks apply
   - Confirm `stage0_runner` mode (`auto`, `local-rag`, `agy`, `claude`, `codex`, `gemini`, or custom command)
3. Apply everything deterministically via `python3 ai-automations/orchestration/setup_deployment_env.py --write ...`, updating `ai-automations/rules/devsecops.config.json`, `deployments/deploy/deploy.config.json`, `ai-automations/observability/prometheus.yml`, and `deployments/security-checks/zap/zap-baseline.conf`.
4. Verify Grafana (`:3000`), Loki (`:3100`), Prometheus (`:9090`), and `.NET` structured logging (`LokiLoggerConfigurationExtensions.cs` or OTLP via Grafana Alloy) are properly wired.
5. Run `bash deployments/ci-gate.sh --skip-deploy --with-pre-agents` and present `deployments/reports/latest-release.html` along with any remaining manual host steps (SSH keys, firewall rules).
```
