# .NET AI-SDLC Project Instructions & Master Contract (`GEMINI.md`)

<!-- Mirror of AGENTS.md for Antigravity and multi-agent compatibility -->

## 0. Mandatory AI-SDLC & Dev Triad Policy (Always On for Every Change)
- **Every change of any kind** in this repository (features, bug fixes, UI tweaks, refactors, scripts, or config changes) **MUST automatically execute through the AI-SDLC (`.agents/skills/ai-sdlc/SKILL.md`) and Dev Triad (`.agents/skills/dev-triad/SKILL.md`)** — even if the user does not explicitly mention "AI-SDLC" or "Dev Triad".
- **Mandatory Human Gates (NEVER skip or auto-approve)**:
  1. **Human Gate 0**: Ground against `docs/PRD.md` (or `docs/prd*.md`) and `docs/AI_ARCHITECTURE.md`, draft/update an ADR in `docs/adr/`, and pause for approval before writing code.
  2. **Human Gate 1**: Draft the full **4-Tier Test Pyramid Specification** (Unit, Integration/Contract, Architecture, and uncapped Reqnroll `.feature` spec), pause for approval, and lock BOTH the `.feature` hash (`triad_evaluator.py --lock-feature`) AND the Gate-1 Test Pyramid Plan (`triad_evaluator.py --lock-plan`).
  3. **Dev Triad (Max 5 Cycles)**: Plan/ground -> implement (AST-guarded) -> deterministically verify **0 `.NET`/Oxlint/Python warnings** (`TreatWarningsAsErrors=true`), full `.NET` (+ optional frontend Vitest) tests, >=90% per-assembly & diff coverage, SCA, Zero-Copyleft License Compliance, and Semgrep/Opengrep SAST.
  4. **Human Gate 2**: Present verified diff + all-green check summary + compiled HTML release report (`deployments/reports/<YYYY-MM-DD>/release-report.html`) and pause for explicit sign-off before committing, pushing, or deploying.
- Enforced permanently via `.agents/rules/mandatory-ai-sdlc.md` (`trigger: always_on`).

## 1. One-Line Pipeline & Setup Entry Points
- **Full Feature / Fix Pipeline**: *"Use `<File>.md` through my AI-SDLC"* -> activates `.agents/skills/ai-sdlc/SKILL.md`.
- **Deployment & Observability Setup in a New Project**: *"Set up deployment environment using setup-deployment-env"* -> activates `.agents/skills/setup-deployment-env/SKILL.md` (also available in `docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`).

## 2. Deployment Policy (Remote vs. Local)
- **Mandatory Remote CI Gate**: ALL deployments to remote/staging/production hosts MUST execute exclusively through the master CI gate runner:
  - Linux / macOS: `deployments/ci-gate.sh`
  - Windows / PowerShell: `deployments/ci-gate.ps1`
  Never bypass the master CI gate (`deployments/deploy/deploy.*` directly) or skip prerequisite quality/security/docs checks when deploying remotely.
- **Configuration Driven**: Target host, SSH port, Compose files, healthcheck URLs, and OpenAPI Swagger URLs live in `deployments/deploy/deploy.config.json` and `ai-automations/rules/devsecops.config.json` (never hardcoded into shared scripts).
- **Fast Local Docker Deployments**: For local development, fast local deployments (`docker compose up -d --build` or `deployments/ci-gate.sh --deploy-target local`) are permitted.

## 3. Production Data, Multi-Tenancy & Zero Hardcoded Data Policy
- **Multi-Tenant Readiness**: Design APIs, queries, and UI components with explicit tenant/authorization scoping unless an ADR explicitly specifies single-tenant operation. Never hardcode tenant IDs, customer lists, or environment credentials in source code.
- **Zero Hardcoded Business Data**: Reference data, catalogs, device/asset lists, and configurations must load dynamically from the database/API. Static fallback arrays mimicking business entities are prohibited in production code.
- **Seeder Isolation**: Any test data seeders must live strictly inside `tests/` projects, never in production assemblies.

## 4. Canonical .NET Stack & Anti-Hallucination Guardrails
- **Authoritative Architecture Guide**: Always follow [`docs/AI_ARCHITECTURE.md`](docs/AI_ARCHITECTURE.md) and query the local `codebase-rag` MCP server before writing code.
- **Physical Solution & Pipeline Config**: Read `ai-automations/rules/devsecops.config.json` for exact `.sln` path, BDD test project, frontend SPA path (if any), and OpenAPI URL.
- **Strict .NET Stack Idioms**:
  - **1 Type Per File (`SA1402` / `SA1649`)**: Exactly 1 top-level C# class, record, interface, or enum per `.cs` file matching the filename. Place API DTOs in dedicated files under `Models/` or `Contracts/`.
  - **OOP & SOLID**: Protect domain invariants via encapsulated methods; favor composition over deep inheritance (`CA1501 <= 4`); use polymorphic strategies instead of monolithic `switch`/`if-else` chains; inject segregated interfaces (`DIP` / `ISP`) via constructor DI.
  - **CQRS Read/Write Segregation**: Separate read queries (`*Queries.cs` / `*QueryHandler.cs` injecting read-only `I*ReadDbContext`) from state-mutating commands (`*CommandHandler.cs` injecting `I*WriteDbContext`). Controllers must never inject concrete `DbContext` or instantiate raw `SqlConnection`/`NpgsqlConnection`.
  - **Zero Warnings (`TreatWarningsAsErrors=true`)**: Enforced by `Directory.Build.props` and `.editorconfig`.
  - **BDD Tests**: Use **Reqnroll + xUnit** (`using Reqnroll;`), never deprecated `TechTalk.SpecFlow`.
  - **Real-Time Push**: Prefer Server-Sent Events (SSE), WebSockets, or SignalR over client polling loops (align with `docs/AI_ARCHITECTURE.md`).
  - **Deterministic AST Guardrails**: Every `write_file` / `edit_file` is checked by `.agents/hooks.json` (`ai-automations/hooks/pre_write_ast_gate.py`) and `validate_code_against_guardrails`.

## 5. Mandatory Observability (Grafana + Loki + Prometheus)
- Every .NET service in this stack MUST emit:
  1. **Structured Logs to Grafana Loki** (using `Serilog.Sinks.Grafana.Loki` via `LokiLoggerConfigurationExtensions` or OpenTelemetry OTLP -> Grafana Alloy -> Loki) with low-cardinality stream labels (`app`, `service_name`, `environment`, `level`) and structured metadata (`SourceContext`, `RequestPath`, `StatusCode`, `TraceId`).
  2. **Prometheus Metrics** (`/metrics` endpoint or OTLP -> Prometheus) for HTTP request latency histograms, 5xx rates, DB query durations, and background queue lag.
  3. **Health Checks** (`/health` returning `200 OK` JSON) for Docker, ZAP DAST, and deployment verification.
- Observability stack lives in `ai-automations/observability/` (and `infrastructure/monitoring/` when provisioned in the project).

## 6. Autonomous AI-SDLC Command Centre Pipeline (Stages 0-4)
- **Stage 0 (Human Gate 0)**: Ground against `docs/PRD.md`, `docs/AI_ARCHITECTURE.md`, and `docs/adr/`. Draft/update ADR and pause for explicit approval.
- **Stage 1 (Local Memory & Physical AST Hook)**: Query `codebase-rag` (`search_hybrid_rag`, `get_canonical_exemplar`). Never bypass `.agents/hooks.json`; fix AST denials immediately.
- **Stage 2 (Dev Triad & Dual Human Gates)**: Coordinate `.agents/skills/dev-triad/SKILL.md` and `.agents/agents/` with **Human Gate 1** (4-tier Test Pyramid Spec + `.feature` & plan SHA-256 locks), bounded 5-cycle Enricher -> Fixer -> Evaluator -> `sec-sast-sca-agent` loop, and **Human Gate 2** (verified diff signoff + HTML release report).
- **Stage 3 (Closed-Loop SRE Healer)**: Use `.agents/skills/sre-healer/SKILL.md` and `ai-automations/orchestration/fetch_telemetry.py` (gapless `[lastExecutionTimeUtc -> NOW]` checkpoints querying Prometheus, Loki, Grafana alerts, and PostgreSQL `pg_stat_statements` + 6-hour cooldowns). Stage fixes only on `sre/<slug>` branches.
- **Stage 4 (Local DevSecOps & Living Memory)**: Use `.agents/skills/devsecops-gate/SKILL.md` (`run_local_devsecops.py` for Semgrep SAST, Trivy/native SCA, License Compliance, OWASP ZAP OpenAPI DAST, and `diff-cover`). Persist reviewer `#ai-pin` / `#ai-ignore` instructions via `record_living_memory_decision` or `record_rag_decision` on `codebase-rag`.
