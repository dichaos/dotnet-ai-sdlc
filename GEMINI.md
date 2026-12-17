# .NET AI-SDLC Master Contract (`GEMINI.md`)

> Authoritative always-on workspace contract. Keep static instructions compact; deep architectural and deployment guides live in `docs/`.

## 1. Risk-Tiered AI-SDLC Lifecycle
Enforced by `.agents/rules/mandatory-ai-sdlc.md`:
- **Track S (Docs / Chore / Cosmetic):** Lint + regression tests + **Human Gate 2** diff sign-off.
- **Track M (Bug Fix / Local Refactor):** Locked regression test (**Gate 1**) -> Dev Triad -> **Gate 2** (ADR optional).
- **Track L (Features / APIs / Schema / Auth / Infra — Default):**
  1. **Human Gate 0:** Ground via `codebase-rag` (`get_feature_context_bundle`), draft ADR in `docs/adr/`, pause for approval.
  2. **Human Gate 1:** Draft 4-tier Test Pyramid (`Unit >= Integration >= BDD`, uncapped Reqnroll `.feature`), pause, then lock both hashes (`triad_evaluator.py --lock-feature` & `--lock-plan`).
  3. **Dev Triad (Max 5 Cycles):** Implement (AST-hook guarded) -> verify via CLI (`triad_evaluator.py --require-locks` + `run_local_devsecops.py --skip-dast`). Never spawn LLM subagents for deterministic CLI runners.
  4. **Human Gate 2:** Present diff + `deployments/reports/<YYYY-MM-DD>/release-report.html`; pause before commit/push/deploy.

## 2. Canonical .NET Stack & Guardrails
- **1 Type Per File (`SA1402`)**, **OOP & SOLID** (`CA1001`, `CA1501`, `CA1502`, `CA1506`), **0 Warnings** (`TreatWarningsAsErrors=true`, `RestorePackagesWithLockFile=true`).
- **CQRS & Clean Boundaries:** Segregated `*Queries.cs`/`*QueryHandler.cs` (`I*ReadDbContext`, read-only) vs `*CommandHandler.cs` (`I*WriteDbContext`). Controllers inject interfaces only (never concrete `DbContext` or raw `NpgsqlConnection`/`SqlConnection`). Domain never imports EF Core, ASP.NET Core, `Npgsql`, or `Dapper`.
- **Multi-Tenancy & Purity:** Zero hardcoded customer/tenant arrays; test seeders belong strictly in `tests/`.
- **Testing & Real-Time:** Reqnroll + xUnit (never `TechTalk.SpecFlow`); prefer SSE/WebSockets/SignalR over polling.
- **Observability:** Emit structured logs to **Grafana Loki** (low-cardinality labels + `TraceId`), metrics to **Prometheus**, traces to **Grafana Tempo** via **Grafana Alloy (OTLP)**, and expose `/health`.

## 3. Pipeline & Deployment Rules
- **Remote / Cloud Deployments:** Always run exclusively through `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` (supports local Compose, SSH VM, or pluggable GCP/AWS/Azure/K8s/IaC `deploy_provider` in `deployments/deploy/deploy.config.json`).
- **Bootstrap / Setup:** Use `.agents/skills/setup-deployment-env/SKILL.md` (`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`) for new repos; use `ai-sdlc` for features, `sre-healer` for Prometheus/Loki/Postgres triage, and `devsecops-gate` for SAST/SCA/ZAP DAST + `#ai-pin`/`#ai-ignore` Living Memory.
