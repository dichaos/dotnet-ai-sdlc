# .NET AI-SDLC Project Instructions & Agent Rules (`AGENTS.md`)

<!-- Mirror of GEMINI.md for multi-agent and cross-tooling compatibility -->

## 0. Mandatory AI-SDLC & Dev Triad Policy (Always On for Every Change)
- **Every change of any kind** in this repository (features, bug fixes, UI tweaks, refactors, scripts, or config changes) **MUST automatically execute through the AI-SDLC (`.agents/skills/ai-sdlc/SKILL.md`) and Dev Triad (`.agents/skills/dev-triad/SKILL.md`)** — even if the user does not explicitly mention "AI-SDLC" or "Dev Triad".
- **Mandatory Human Gates (NEVER skip or auto-approve)**:
  1. **Human Gate 0**: Ground against `docs/PRD.md` and `docs/AI_ARCHITECTURE.md`, draft/update ADR in `docs/adr/`, and pause for approval before writing code.
  2. **Human Gate 1**: Draft the full **4-Tier Test Pyramid Specification** (Unit, Integration/Contract, Architecture, and uncapped Reqnroll `.feature` spec), pause for approval, and lock both the `.feature` hash (`triad_evaluator.py --lock-feature`) and the Gate-1 Test Pyramid Plan (`triad_evaluator.py --lock-plan`).
  3. **Dev Triad (Max 5 Cycles)**: Plan/ground -> implement (AST-guarded) -> deterministically verify **0 `.NET`/Oxlint/Python warnings** (`TreatWarningsAsErrors=true`), full `.NET` (+ optional frontend) tests, >=90% per-assembly & diff coverage, SCA, Zero-Copyleft License Compliance, and Semgrep/Opengrep SAST.
  4. **Human Gate 2**: Present verified diff + all-green check summary + compiled HTML release report (`deployments/reports/<YYYY-MM-DD>/release-report.html`) and pause for explicit sign-off before committing, pushing, or deploying.
- Enforced permanently via `.agents/rules/mandatory-ai-sdlc.md` (`trigger: always_on`).

## 1. Deployment Policy (Remote vs. Local)
- **Mandatory Remote CI Gate**: ALL deployments to remote/staging/production hosts MUST run exclusively through `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` with zero skipped quality/security/docs gates.
- **Deployment Setup in a New Project**: Run `setup-deployment-env` (`.agents/skills/setup-deployment-env/SKILL.md` or `docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`) to populate `ai-automations/rules/devsecops.config.json` and `deployments/deploy/deploy.config.json` for your target host, containers, and observability endpoints.
- **Fast Local Docker Deployments**: Local dev deployments via `docker compose up -d --build` or `deployments/ci-gate.sh --deploy-target local` are permitted.

## 2. Production Data, Multi-Tenancy & Zero Hardcoded Data Policy
- All services, APIs, queries, and UI components must respect authorization/tenant boundaries dynamically without hardcoded company, fleet, or customer arrays.
- Test seeders belong strictly in `tests/` projects, never in production assemblies.

## 3. Canonical .NET Stack & Anti-Hallucination Guardrails
- Follow [`docs/AI_ARCHITECTURE.md`](docs/AI_ARCHITECTURE.md) and query `codebase-rag` before writing code.
- **1 Type Per File (`SA1402`)**, **OOP & SOLID** (`CA1501`/`CA1502`/`CA1506`), **CQRS Read/Write Segregation**, **Interface DI in Controllers**, **EF Core** (no ad-hoc `new NpgsqlConnection` / `new SqlConnection`), **Reqnroll + xUnit** (never `TechTalk.SpecFlow`), **0 Warnings** (`Directory.Build.props` + `.editorconfig`), and **Grafana + Loki + Prometheus** structured logging & metrics.
- Every file edit/write is physically verified by `.agents/hooks.json` (`ai-automations/hooks/pre_write_ast_gate.py`).

## 4. Closed-Loop SRE (Grafana + Loki + Prometheus + PostgreSQL) & DevSecOps
- Use `.agents/skills/sre-healer/SKILL.md` and `ai-automations/orchestration/fetch_telemetry.py` for gapless `[lastExecutionTimeUtc -> NOW]` monitoring of Prometheus Golden Signals, **Grafana Loki** `{app=~".+", level=~"error|critical"}` log streams, Grafana alerts, and PostgreSQL `pg_stat_statements`.
- Use `.agents/skills/devsecops-gate/SKILL.md` (`run_local_devsecops.py`) for SAST, SCA, License Compliance, ZAP OpenAPI DAST, `diff-cover`, and `#ai-pin` / `#ai-ignore` Living Memory persistence via `codebase-rag`.
