# dotnet-ai-sdlc (.NET + Grafana/Loki Edition)

Built specifically for **Google Antigravity**, this 100% free open-source **AI-SDLC & DevSecOps starter kit** is designed for **home labs, solo builders, and startups** that want to ship **professional-grade `.NET` software** with just a **$200/year subscription** — pairing human-gated multi-agent automation (ASP.NET Core, Clean Architecture, EF Core, Reqnroll BDD, optional React/TypeScript SPA) with local DevSecOps gates and always-on **Grafana + Loki + Prometheus + Grafana Alloy (OTLP)** observability.

## Table of Contents

- [Traditional Manual SDLC vs. Antigravity AI-SDLC](#traditional-manual-sdlc-vs-antigravity-ai-sdlc)
- [1. End-to-End AI-SDLC Pipeline (Human Gates, Agents & OSS Quality Stack)](#1-end-to-end-ai-sdlc-pipeline-human-gates-agents--oss-quality-stack)
- [2. Where Humans Are in the Loop (Zero Blind Auto-Merges)](#2-where-humans-are-in-the-loop-zero-blind-auto-merges)
- [3. Agent Roster & Responsibilities (9 Specialized Subagents)](#3-agent-roster--responsibilities-9-specialized-subagents)
  - [Execution Modes: Pipeline vs. Manual vs. Antigravity Scheduled Automations](#execution-modes-pipeline-vs-manual-vs-antigravity-scheduled-automations)
- [4. Open-Source `.NET` DevSecOps & Observability Stack](#4-open-source-net-devsecops--observability-stack)
- [5. How to Set Up a New or Existing `.NET` Project](#5-how-to-set-up-a-new-or-existing-net-project)
- [6. How to Use This with Your Antigravity Agents](#6-how-to-use-this-with-your-antigravity-agents)
- [7. Running Kit Verification Tests](#7-running-kit-verification-tests)

---

## Traditional Manual SDLC vs. Antigravity AI-SDLC

In a **traditional manual SDLC**, teams lose days to linear handoffs, slow PR waits, late regression testing, expensive SaaS security audits discovered too late, and reactive production firefighting:

![Traditional Manual SDLC Pipeline](./docs/images/traditional-sdlc-pipeline.jpg)

With **Google Antigravity + this starter kit**, you remain in full architectural and release control at **3 explicit Human Gates** while specialized agents handle specification drafting, AST-guarded implementation, zero-warning `.NET` builds, free local DevSecOps checks, and closed-loop Grafana/Loki/Prometheus SRE triage:

![AI-SDLC Pipeline with Google Antigravity (.NET Edition)](./docs/images/ai-sdlc-antigravity-pipeline.jpg)

---

## 1. End-to-End AI-SDLC Pipeline (Human Gates, Agents & OSS Quality Stack)

```mermaid
flowchart TD
    Req["1. Plain-English Feature, Bug, or SRE Ticket"] --> Stage0["Stage 0: Ground against PRD, ADRs & codebase-rag MCP"]
    Stage0 --> Gate0{"HUMAN GATE 0: Approve ADR?"}
    Gate0 -->|Revise| Stage0

    Gate0 -->|Approved| QAAgent["QA-spec-agent: Propose 4-Tier Test Pyramid & Reqnroll .feature"]
    QAAgent --> Gate1{"HUMAN GATE 1: Approve 4-Tier Test Pyramid?"}
    Gate1 -->|Adjust Tests| QAAgent
    Gate1 -->|Approved| Lock["triad_evaluator.py: SHA-256 Lock .feature & Pyramid Plan"]

    subgraph DevTriad ["Bounded Dev Triad Loop (Max 5 Cycles)"]
        Lock --> Enricher["triad-enricher-agent (Read-Only): Query codebase-rag & Plan Diff"]
        Enricher --> Fixer["triad-fixer-agent: Write Code + Tests"]
        Fixer -.-> ASTHook["PreToolUse Hook: Physical Tree-Sitter AST Guard (SA1402 / DIP / Domain)"]
        ASTHook -.->|Deny Violation| Fixer
        ASTHook -->|Allow| Evaluator["triad-evaluator-agent: Zero-Warning Build + 4-Tier Tests + Full Suite"]
        Evaluator --> SecSAST["sec-sast-sca-agent: Opengrep, DevSkim, Gitleaks, OSV, Syft/Grype, Coverage"]
        SecSAST -->|Fail & Cycle < 5| Enricher
    end

    SecSAST -->|All Green| SecDAST["sec-dast-agent (Optional Live API): OWASP ZAP + Nuclei"]
    SecDAST --> Gate2{"HUMAN GATE 2: Review Diff & Release Report"}
    Gate2 -->|Feedback / #ai-pin / #ai-ignore| RAGLearn["codebase-rag Living Memory + Enricher"]
    RAGLearn --> Enricher

    Gate2 -->|Signed Off| CIGate["Master CI Gate (ci-gate.sh / ci-gate.ps1 / act / Woodpecker)"]
    CIGate --> Report["collate-report.py -> release-report.html (--fail-on-gate)"]
    Report -->|Release Gate: PASSED| Deploy["deploy.sh / remote-deploy.sh (Local Compose or SSH Host)"]
    Deploy --> Obs["Always-On Grafana + Loki 3.x + Prometheus + Alloy OTLP"]

    subgraph ClosedLoopSRE ["Closed-Loop Autonomous SRE (telemetry checkpointed)"]
        Obs --> SREFetch["fetch_telemetry.py: Gapless [lastExecutionTimeUtc -> NOW] Snapshot"]
        SREFetch --> SREAnom["sre-anomaly-detector-agent: Prometheus Golden Signals + Grafana Alerts"]
        SREFetch --> SRELog["sre-error-log-agent: Grafana Loki Error/Fatal Streams"]
        SREFetch --> SRESQL["sre-slow-query-agent: Postgres pg_stat_statements > 250ms"]
        SREAnom & SRELog & SRESQL -->|Branch sre/slug| QAAgent
    end
```

---

## 2. Where Humans Are in the Loop (Zero Blind Auto-Merges)

| Gate / Touchpoint | When It Triggers | Human Responsibility | What Enforces It |
| :--- | :--- | :--- | :--- |
| **Human Gate 0** | Before writing any code | Approve the drafted Architecture Decision Record (`docs/adr/`) | `mandatory-ai-sdlc.md` (`always_on`) |
| **Human Gate 1** | After ADR approval | Review & approve the 4-tier Test Pyramid (Unit, Integration, Architecture, uncapped Reqnroll `.feature`) | `triad_evaluator.py --lock-feature` & `--lock-plan` (SHA-256) |
| **Human Gate 2** | After Dev Triad & OSS scans go green | Review `git diff` + `deployments/reports/latest-release.html` and authorize commit/push/deploy | Coordinator stop & signoff gate |
| **Living Memory (`#ai-pin` / `#ai-ignore`)** | During Gate 2 or PR reviews | Leave `#ai-pin: <rule>` or `#ai-ignore: <signature>` feedback to permanently steer future runs | `codebase-rag` (`record_living_memory_decision`) |

---

## 3. Agent Roster & Responsibilities (9 Specialized Subagents)

| Agent File (`.agents/agents/`) | Phase | Permissions | What It Does |
| :--- | :--- | :--- | :--- |
| **`QA-spec-agent.md`** | Gate 1 | Spec authoring only (`.feature` + plan JSON) | Inspects `devsecops.config.json` and `codebase-rag`; drafts all 4 Test Pyramid tiers (`unit`, `integration`, `architecture`, `bdd`) |
| **`triad-enricher-agent.md`** | Dev Triad 1/4 | Read-only + `codebase-rag` MCP | Diagnoses evaluator/security failures, pulls canonical `.NET` exemplars, emits a surgical implementation plan |
| **`triad-fixer-agent.md`** | Dev Triad 2/4 | Write code & tests (AST-hook guarded) | Implements C# domain/application/API code, optional SPA code, and Reqnroll steps while blocked physically by `pre_write_ast_gate.py` |
| **`triad-evaluator-agent.md`** | Dev Triad 3/4 | Deterministic CLI only | Executes `triad_evaluator.py`: SHA-256 Gate-1 locks, Tree-Sitter AST, `TreatWarningsAsErrors=true` build, targeted BDD, and full test suite |
| **`sec-sast-sca-agent.md`** | Dev Triad 4/4 | Security CLI only | Runs Opengrep/Semgrep, Microsoft DevSkim, Gitleaks, OSV-Scanner, Syft CycloneDX SBOM, Grype, License Audit, and `diff-cover` |
| **`sec-dast-agent.md`** | Stage 4 (Live API) | DAST CLI only | Runs OWASP ZAP OpenAPI scan (+ optional Nuclei) against running local/staging `.NET` API and routes findings back into Dev Triad |
| **`sre-anomaly-detector-agent.md`** | SRE 1/3 | Telemetry read + ticket | Audits Prometheus Golden Signals and active Grafana Alerts across `[lastExecutionTimeUtc -> NOW]` with 6-hour cooldowns |
| **`sre-error-log-agent.md`** | SRE 2/3 | Loki read + ticket | Inspects Grafana Loki error/critical streams, suppresses documented `#ai-ignore` noise, and files minimal repro tickets |
| **`sre-slow-query-agent.md`** | SRE 3/3 | Postgres read + ticket | Analyzes `pg_stat_statements` queries exceeding `250ms` and designs non-transactional `CREATE INDEX CONCURRENTLY` or EF Core fixes |

### Execution Modes: Pipeline vs. Manual vs. Antigravity Scheduled Automations

Not every agent runs on every prompt — they are intentionally split by cadence and trigger:

| Execution Mode | Agents / Skills | How & When It Runs |
| :--- | :--- | :--- |
| **Automatic Inside Feature / Bug Pipeline (`ai-sdlc` & `dev-triad`)** | `QA-spec-agent`, `triad-enricher-agent`, `triad-fixer-agent`, `triad-evaluator-agent`, `sec-sast-sca-agent` | Triggered automatically whenever you ask Antigravity to build a feature, fix a bug, or refactor code (e.g., *"Use `MyFeature.md` through my AI-SDLC"*). Pauses automatically at Human Gates 0, 1, and 2. |
| **Manual / On-Demand Invocation** | `sec-dast-agent` (`devsecops-gate`), `setup-deployment-env`, Stage-0 pre-deploy checks (`ci-gate.sh --with-pre-agents`) | Run `setup-deployment-env` once per new repository to configure host, DB, OpenAPI, and Stage-0 runner. Run `sec-dast-agent` on demand whenever your `.NET` API is running locally or in staging (also invoked automatically by `ci-gate.sh` when the API is reachable). |
| **Antigravity Scheduled Automations (`--install-sre-automation`) or Manual SRE Sweep (`sre-healer`)** | `sre-anomaly-detector-agent` (`*/30 * * * *`), `sre-error-log-agent` (`*/30 * * * *`), `sre-slow-query-agent` (`0 */2 * * *`) | Installed as 3 isolated background sidecar manifests in `~/.gemini/config/automations/sre-*.json` when you pass `--install-sre-automation` to `install.py` — or run manually anytime via the `sre-healer` skill. All fixes are staged on isolated `sre/<slug>` branches for Human Gate review. |

---

## 4. Open-Source `.NET` DevSecOps & Observability Stack

Every tool below writes structured JSON results into the report directory so **`deployments/reports/collate-report.py`** surfaces all of them cleanly in **`release-report.html`**:

| Stage / Pillar | Free OSS Tooling | License | Report Artifact Reflected in `release-report.html` |
| :--- | :--- | :--- | :--- |
| **SAST (Rules + SOLID)** | **Opengrep** / **Semgrep** | LGPL-2.1 / LGPL | `semgrep-report.json` (`p/owasp-top-ten`, `csharp-solid-rules.yml`, `custom-architecture.yml`) |
| **SAST (C# Native)** | **Microsoft DevSkim** (`devskim`) | MIT | `devskim-report.json` (converted from SARIF; blocks on errors) |
| **Secret Scanning** | **Gitleaks** | MIT | `gitleaks-report.json` (repo + git history scan; blocks on any leak) |
| **.NET Quality & Arch** | **Roslyn** + **NetArchTest.Rules** + optional **Meziantou/Roslynator** | MIT / Apache-2.0 | `Directory.Build.props` (`TreatWarningsAsErrors=true`) + `.trx` Architecture tier |
| **Coverage** | **Coverlet** + `check-coverage.py` | MIT | `coverage-summary.json` (enforces `>= 90%` per assembly, excludes `*Tests*`) |
| **Mutation Testing** | **Stryker.NET** (`dotnet stryker`) | Apache-2.0 | `stryker-report.json` (killed vs survived mutants when enabled) |
| **Native SCA** | `dotnet list package --vulnerable` + `npm audit` | MIT | `sca-report.json` (NuGet transitive + npm blocking `HIGH/CRITICAL`) |
| **Lockfile Advisory DB** | **Google OSV-Scanner** | Apache-2.0 | `osv-report.json` |
| **SBOM & Vuln Match** | **Anchore Syft** + **Anchore Grype** | Apache-2.0 | `sbom.cdx.json` + `sbom-summary.json` + `grype-report.json` |
| **License Audit** | Built-in `.nuspec` + npm Auditor | MIT | `license-report.json` (blocks `GPL`/`AGPL` copyleft packages) |
| **Lifecycle & LTS** | `check_and_update_dependencies.py` | MIT | `dependency-report.json` (checks `endoflife.date/api/dotnet.json`, NuGet, npm, Dockerfiles) |
| **DAST** | **OWASP ZAP** + **Nuclei** | Apache-2.0 / MIT | `zap-report.json` + `nuclei-report.json` (OpenAPI DAST when API is live or `dast_mode=required`) |
| **Local CI Runners** | **`nektos/act`** & **Woodpecker CI** | MIT / Apache-2.0 | Templates installed in `.github/workflows/ai-sdlc-ci-gate.yml` & `ai-automations/templates/ci/` |
| **Observability** | **Grafana + Loki 3.x + Prometheus + Grafana Alloy (OTLP)** | AGPL-3.0 / Apache-2.0 | Wired via `LokiLoggerConfigurationExtensions.cs` & `OpenTelemetryExtensions.cs` |

---

## 5. How to Set Up a New or Existing `.NET` Project

### Step 1 — Install Python Dependencies
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### Step 2 — Clone for a New Project OR Install into an Existing `.NET` Repository

`src/` is kept **empty and reserved exclusively for your `.NET` application source code**. All AI-SDLC rules, configs, agents, CI gates, and observability files live cleanly outside `src/` (`.agents/`, `ai-automations/`, `deployments/`, `docs/`, `.editorconfig`, `Directory.Build.props`, `GEMINI.md`).

* **Option A — Starting a brand-new `.NET` project (clone directly & bootstrap in-place):**
  ```bash
  git clone https://github.com/dichaos/dotnet-ai-sdlc.git MyNewDotNetApp
  cd MyNewDotNetApp
  python3 install.py --target . --install-sre-automation
  ```
* **Option B — Adding to an existing `.NET` repository:**
  ```bash
  git clone https://github.com/dichaos/dotnet-ai-sdlc.git
  python3 dotnet-ai-sdlc/install.py --target /path/to/MyExistingRepo --install-sre-automation
  ```
This installs or bootstraps `.agents/`, `GEMINI.md`, `AGENTS.md`, `.editorconfig`, `Directory.Build.props`, `.semgrepignore`, `ai-automations/`, `deployments/`, `infrastructure/monitoring/`, `docs/`, `.github/workflows/ai-sdlc-ci-gate.yml`, registers `codebase-rag` in `~/.gemini/config/mcp_config.json`, and runs initial topology discovery.

### Step 3 — (Optional) Install Free Local OSS Security & CI Tools
```bash
bash /path/to/MyDotNetRepo/ai-automations/scripts/install-oss-tools.sh
```
*(Or on Windows PowerShell: `.\ai-automations\scripts\install-oss-tools.ps1`.)*  
Installs `opengrep`, `gitleaks`, `osv-scanner`, `syft`, `grype`, `nuclei`, `act`, `Microsoft.CST.DevSkim.CLI`, and `dotnet-stryker`. If any optional CLI is not yet installed, `security-checks.sh` records `SKIPPED` cleanly in `release-report.html` rather than crashing offline workflows (or enable `"use_docker_fallbacks": true` in `ai-automations/rules/devsecops.config.json`).

### Step 4 — Boot Always-On Grafana + Loki + Prometheus + Alloy
```bash
docker compose -f /path/to/MyDotNetRepo/ai-automations/observability/docker-compose.observability.yml up -d
```
* **Grafana**: `http://localhost:3000` (`admin` / `local-dev-admin`)
* **Loki**: `http://localhost:3100`
* **Prometheus**: `http://localhost:9090`
* **Grafana Alloy (OTLP gRPC / HTTP)**: `localhost:4317` / `localhost:4318`

In your `.NET` API `Program.cs`, wire either Serilog -> Loki (`ai-automations/templates/dotnet/Logging/LokiLoggerConfigurationExtensions.cs`) or OpenTelemetry OTLP -> Alloy (`OpenTelemetryExtensions.cs`).

### Step 5 — Configure Deployment, DB Target, OpenAPI & Stage-0 Runner (`setup-deployment-env`)
Open Antigravity in your repository and paste the prompt from **`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`** (or run the CLI directly):
```bash
python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . --discover-only
```
This configures everything project-specific inside `devsecops.config.json`, `deployments/deploy/deploy.config.json`, and `prometheus.yml`:
1. **Deployment host**: `local` Docker Compose vs `remote` SSH host/port/user/directory (`deploy.sh` / `deploy.ps1`). *(Deploy-time database migrations are intentionally excluded.)*
2. **Database telemetry target**: `db_engine` (`postgres` | `sqlserver` | `sqlite` | `none`), `pg_container`, `pg_user`, `pg_db`.
3. **OpenAPI DAST, `/health` & Frontend SPA**: auto-detects `.NET 8` Swashbuckle (`/swagger/v1/swagger.json`) vs `.NET 9+` `MapOpenApi` (`/openapi/v1.json`), port, healthcheck route, `dast_mode`, and `--no-frontend`.
4. **Stage-0 AI runner**: configures `stage0_runner` (`auto`, `local-rag`, `agy`, `claude`, `codex`, `gemini`, or custom command) shared across all `run-pre-deploy-*.{sh,ps1}` scripts.

### Step 6 — Run the Pipeline & Inspect the Report
```bash
bash deployments/ci-gate.sh --skip-deploy
```
Or run the GitHub Actions workflow locally via Docker using **`nektos/act`**:
```bash
act pull_request -W .github/workflows/ai-sdlc-ci-gate.yml
```
Open **`deployments/reports/latest-release.html`** to inspect test pyramid tiers, coverage, mutation score, secrets/SAST/SCA/SBOM/license compliance, and observability endpoints.

---

## 6. How to Use This with Your Antigravity Agents

Once installed or cloned, Antigravity automatically loads `GEMINI.md`, `.agents/rules/mandatory-ai-sdlc.md`, all 7 skills under `.agents/skills/`, all 9 agents under `.agents/agents/`, the PreToolUse AST hook (`.agents/hooks.json`), and the `codebase-rag` MCP server.

### 6.1 Run a Feature or Bug Through the Full AI-SDLC (`ai-sdlc`)
Write a short plain-English spec (e.g., `MyFeature.md`) and tell Antigravity:
```text
Use MyFeature.md through my AI-SDLC
```
*(Because `.agents/rules/mandatory-ai-sdlc.md` is `always_on`, even plain requests like `"Add cursor pagination to GET /api/orders"` automatically follow the same gated pipeline.)*

What happens next:
1. **Human Gate 0**: Antigravity grounds against `docs/PRD.md`, `docs/AI_ARCHITECTURE.md`, and `codebase-rag`, drafts/updates an ADR in `docs/adr/`, opens it in the side panel, and **stops for your approval** (`approve` or request changes).
2. **Human Gate 1**: `QA-spec-agent` proposes the full **4-Tier Test Pyramid** (Unit, Integration, Architecture, and Reqnroll `.feature` BDD scenarios) and **stops for your approval**. Once approved, `triad_evaluator.py` SHA-256 locks both the `.feature` file and `.agents/triad-gate1-plan.json`.
3. **Bounded Dev Triad (Max 5 Cycles)**: Runs Enricher -> AST-Guarded Fixer -> Deterministic Evaluator (`dotnet build -p:TreatWarningsAsErrors=true` + full suite) -> Security Gate (`Opengrep`, `DevSkim`, `Gitleaks`, `OSV-Scanner`, `Syft/Grype`, License Check, Coverage `>= 90%`).
4. **Human Gate 2**: Presents the verified `git diff` and `deployments/reports/latest-release.html` and **stops for your sign-off** before committing, pushing, or deploying.

### 6.2 Call the Autonomous Dev Triad Directly (`dev-triad`)
When you already have an approved ADR or backlog item and want to run the bounded QA + Triad loop directly:
```text
Run dev-triad on docs/backlog.md item #4
```
* **Lean Single-Session Mode (Default)**: Runs all stages in one session to minimize token usage while preserving all deterministic gates and SHA-256 locks.
* **Isolated Subagent Mode**: If you prefer dedicated context windows per role (`QA-spec-agent`, `triad-enricher-agent`, `triad-fixer-agent`, `triad-evaluator-agent`, `sec-sast-sca-agent`), explicitly ask:
  ```text
  Run dev-triad using isolated subagents on MyFeature.md
  ```

### 6.3 Teach Permanent Rules via Living Memory (`#ai-pin` & `#ai-ignore`)
During **Human Gate 2** or any code review in Antigravity chat, include inline memory tags:
```text
#ai-pin: Always use decimal (never double) for invoice totals and tax rates
#ai-ignore: Ignore transient startup connection retries during local Docker Compose boot
```
Antigravity immediately persists these via `codebase-rag` (`record_living_memory_decision`), so future `QA-spec-agent` and `triad-enricher-agent` runs retrieve and enforce them automatically.

### 6.4 Run Security & Live API DAST (`devsecops-gate` & `sec-dast-agent`)
* **Static + Supply Chain + Coverage Sweep**:
  ```text
  Run devsecops-gate on my current branch
  ```
* **Live API DAST (OWASP ZAP + optional Nuclei)** while your `.NET` API is running locally or in staging:
  ```text
  Run Stage 4 DAST using sec-dast-agent against my running API
  ```

### 6.5 Run Autonomous SRE Triage (`sre-healer`)
* **On-Demand Sweep** across Prometheus Golden Signals, Grafana Alerts, Grafana Loki error streams, and PostgreSQL `pg_stat_statements`:
  ```text
  Run sre-healer to audit Grafana, Loki, Prometheus, and slow SQL queries
  ```
* **Scheduled Background Automations**: Running `install.py --install-sre-automation` registers 3 isolated Antigravity automations (`sre-anomaly-detector`, `sre-error-log`, `sre-slow-query`) in `~/.gemini/config/automations/`. Any proposed fixes are staged on dedicated `sre/<slug>` branches for your review — never auto-merged to `main`.

### 6.6 Configure a New Project or Deploy via CI Gate
* **First-time project configuration** (`setup-deployment-env`): paste [`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`](docs/prompts/SETUP_DEPLOYMENT_PROMPT.md) into Antigravity, or prompt:
  ```text
  Use setup-deployment-env to inspect this repo and configure my deployment target, OpenAPI DAST, DB observability, and Stage-0 runner
  ```
* **Deploy through the Master CI Gate** (`deploy-via-ci-gate`):
  ```text
  Deploy using deploy-via-ci-gate to local
  ```
  *(or `to remote` once your SSH host is configured in `deployments/deploy/deploy.config.json`).*

---

## 7. Running Kit Verification Tests

```bash
/opt/homebrew/bin/python3 -W error::DeprecationWarning -m unittest discover -s ai-automations/tests -v
```
