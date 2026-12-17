# dotnet-ai-sdlc — Lights-On Coding Factory for .NET

A free, open-source **Lights-On Coding Factory** built for **Google Antigravity**—designed for **home labs, solo builders, and startups** shipping **production-grade `.NET` software** on a **\$200/year subscription**.

Instead of risky "lights-out" unsupervised AI coding, your agents handle spec drafting, AST-guarded implementation, zero-warning `.NET` builds, local DevSecOps gates, and **Grafana + Loki + Prometheus + Tempo** SRE triage while **humans retain control at risk-tiered Architecture, Test Pyramid, and Release Gates**. Because ~90% of the kit uses open standards (`AGENTS.md`, Markdown skills, stdio MCP, Python/Docker CLIs), it is **easy to port to Claude Code, OpenAI Codex, Cursor, or Gemini CLI** and **straightforward to run in cloud CI/runners**.

---

## Contents
- [5-Minute Quickstart](#5-minute-quickstart)
- [Traditional SDLC vs. Lights-On Coding Factory](#traditional-sdlc-vs-lights-on-coding-factory)
- [End-to-End Pipeline Flow](#end-to-end-pipeline-flow)
- [Deploy Anywhere (Local, VM, or GCP / AWS / Azure)](#deploy-anywhere-local-vm-or-gcp--aws--azure)
- [Porting to Other AI Tools & Cloud Execution](#porting-to-other-ai-tools--cloud-execution)
- [Architecture & Deep-Dive Documentation](#architecture--deep-dive-documentation)

---

## 5-Minute Quickstart

`src/` is kept **empty for your `.NET` application code**—all agents, rules, CI gates, and observability configs stay cleanly outside `src/`.

### 1. Clone (or install into an existing `.NET` repo) & bootstrap
```bash
# New project (clone directly):
git clone https://github.com/dichaos/dotnet-ai-sdlc.git MyNewApp && cd MyNewApp
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python3 install.py --target . --install-sre-automation

# Or install into an existing .NET repository (use --upgrade later to pull kit updates safely):
python3 dotnet-ai-sdlc/install.py --target /path/to/ExistingRepo --install-sre-automation
```

### 2. Boot local observability & configure your environment
```bash
docker compose -f ai-automations/observability/docker-compose.observability.yml up -d
```
Then paste [`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`](./docs/prompts/SETUP_DEPLOYMENT_PROMPT.md) into Antigravity to auto-detect your `.sln`, OpenAPI route, DB telemetry, and **local / SSH / GCP / AWS / Azure** deployment targets.

### 3. Build & ship with one prompt
Write a plain-English spec (`MyFeature.md`) and tell Antigravity:
```text
Use MyFeature.md through my AI-SDLC
```
Antigravity drafts the ADR (**Gate 0**), drafts & SHA-256 locks the 4-tier Test Pyramid (**Gate 1**), runs the AST-guarded Dev Triad + full OSS security gate, and stops for your sign-off (**Gate 2**) with `deployments/reports/latest-release.html`.

Verify the full CI quality & security gate anytime locally:
```bash
bash deployments/ci-gate.sh --skip-deploy
```

---

## Traditional SDLC vs. Lights-On Coding Factory

Traditional manual pipelines lose days to linear handoffs, late regression testing, expensive SaaS security gates, and reactive firefighting:

![Traditional Manual SDLC Pipeline](./docs/images/traditional-sdlc-pipeline.jpg)

With the **Lights-On Coding Factory**, specialized agents automate planning, AST-guarded coding, zero-warning builds, free local DevSecOps, and closed-loop SRE triage—pausing at risk-tiered human checkpoints:

![AI-SDLC Pipeline with Google Antigravity (.NET Edition)](./docs/images/ai-sdlc-antigravity-pipeline.jpg)

---

## End-to-End Pipeline Flow

```mermaid
%%{init: {'theme': 'neutral', 'themeVariables': {'fontSize': '12px'}, 'flowchart': {'nodeSpacing': 24, 'rankSpacing': 28, 'padding': 8, 'curve': 'basis'}}}%%
flowchart TD
    Req["Feature, Bug, or SRE Ticket"] --> Stage0["Stage 0: Ground via codebase-rag\n& Draft ADR (Track L)"]
    Stage0 --> Gate0{"HUMAN GATE 0\nApprove ADR?"}
    Gate0 -->|Revise| Stage0

    Gate0 -->|Approved| QAAgent["QA-spec-agent\n4-Tier Test Pyramid + Reqnroll .feature"]
    QAAgent --> Gate1{"HUMAN GATE 1\nApprove Test Pyramid?"}
    Gate1 -->|Refine| QAAgent
    Gate1 -->|Approved| Lock["SHA-256 Lock .feature\n& Gate-1 Plan"]

    subgraph DevTriad ["Bounded Dev Triad (Max 5 Cycles)"]
        direction TB
        Lock --> Enricher["Enricher (Read-Only)\n1-Call Context Bundle + Scope Plan"]
        Enricher --> Fixer["Fixer (AST-Guarded)\nWrite .NET Code + All 4 Test Tiers"]
        Fixer -.-> ASTHook["PreToolUse Hook\nTree-Sitter AST Guard"]
        ASTHook -.->|Deny| Fixer
        ASTHook -->|Allow| Eval["0-Token CLI Evaluator\n0-Warn Build, 4-Tier Tests, Coverage"]
        Eval --> SecGate["0-Token CLI Security Gate\nSemgrep, DevSkim, Gitleaks, OSV, Syft/Grype, License"]
        SecGate -->|Compact Errors, Cycle < 5| Enricher
    end

    SecGate -->|All Green| DAST["Optional Live DAST\nOWASP ZAP + Nuclei"]
    DAST --> Gate2{"HUMAN GATE 2\nApprove Diff & Report?"}
    Gate2 -->|"#ai-pin / #ai-ignore"| RAG["Living Memory\ncodebase-rag"]
    RAG --> Enricher

    Gate2 -->|Signed Off| CIGate["Master CI Gate\nci-gate.sh / ci-gate.ps1"]
    CIGate --> Report["release-report.html\n(--fail-on-gate)"]
    Report -->|PASSED| Deploy["Pluggable Stage 3 Deploy\nLocal, SSH VM, GCP, AWS, Azure, K8s"]
    Deploy --> Obs["Grafana + Loki + Prometheus\n+ Tempo + Alloy OTLP"]

    subgraph SRE ["Closed-Loop SRE (Gapless Checkpoints -> sre/slug Branch)"]
        direction LR
        Obs --> Fetch["fetch_telemetry.py"]
        Fetch --> Anom["Prometheus & Alerts"]
        Fetch --> Logs["Loki Error Streams"]
        Fetch --> SQL["Postgres > 250ms"]
    end
    Anom & Logs & SQL --> QAAgent
```

> **Risk-Tiered Autonomy:** Trivial docs/typos (**Track S**) and localized bugfixes (**Track M**) skip heavy ADR/BDD ceremony while keeping AST, 0-warning builds, tests, and Gate 2 sign-off intact; features, APIs, schemas, auth, and infra (**Track L**) run the full pipeline above. See [Pipeline, Agents & Token Engineering](./docs/PIPELINE_AND_AGENTS.md).

---

## Deploy Anywhere (Local, VM, or GCP / AWS / Azure)

Stages 0–2 + `--fail-on-gate` stay identical everywhere; **Stage 3 (`deployments/deploy/deploy.{sh,ps1}`) is pluggable** via `deployments/deploy/deploy.config.json` (`environments.<name>`):

- **Local Dev:** `docker-compose-local` (Compose + Grafana/Loki/Prometheus/Tempo bound to `127.0.0.1`).
- **Remote VM / Home Lab:** `docker-compose-ssh` (secret-safe `rsync`, immutable prebuilt image promotion + auto-rollback).
- **Higher Cloud Environments:** Plug in **GCP** (Cloud Run / GKE), **AWS** (ECS Fargate / App Runner / EKS), **Azure** (Container Apps / AKS), **Kubernetes/Helm**, **Terraform**, or **Pulumi** via `deploy_provider`, `deploy_command`, and `post_deploy_health_url`:
  ```bash
  # Configure once (or interactively via setup-deployment-env):
  python3 ai-automations/orchestration/setup_deployment_env.py --repo-root . \
    --env-name prod --deploy-target prod --deploy-provider azure-container-apps \
    --deploy-command "az acr build --registry \$ACR --image \$PROJECT_NAME:\$DEPLOY_IMAGE_TAG . && az containerapp update ..." \
    --post-deploy-health-url "https://api.example.com/health" --write

  # Deploy through the full quality + security gate:
  bash deployments/ci-gate.sh --target prod
  ```
Full GCP, AWS, Azure, Helm, and Terraform recipes live in **[Cloud & Higher-Environment Deployments](./docs/CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md)**.

---

## Portability to Other AI Tools & Cloud Execution

- **Other Agentic Tools (Claude Code, OpenAI Codex, Cursor, Windsurf, Gemini CLI):** ~90% works unmodified (`AGENTS.md`, Markdown skills, stdio `codebase-rag` MCP, Python/Docker CLI gates). `pre_write_ast_gate.py` natively accepts **both Antigravity and Claude Code** `PreToolUse` JSON payloads, making porting a ~5-minute adapter setup.
- **Cloud Agent Execution:** Every deterministic gate and telemetry collector runs headlessly in GitHub Actions, Cloud Run Jobs, ECS Tasks, or Kubernetes. Moving from laptop to cloud requires only mapping interactive Human Gates to async PR approval labels, switching from a flat IDE subscription to API keys (mitigated by our progressive RAG & 0-token CLI optimizations), and scoping runner tokens to feature branches.

Read the complete guide and honest trade-offs in **[Portability & Cloud Agent Execution](./docs/PORTABILITY_AND_CLOUD_AGENTS.md)**.

---

## Architecture & Deep-Dive Documentation

All detailed design rationales, tool tables, and operational runbooks live under `docs/`:

| Guide | What You'll Learn (How & Why) |
| :--- | :--- |
| **[Pipeline, Agents & AI Token Engineering](./docs/PIPELINE_AND_AGENTS.md)** | Risk-tiered Track S/M/L gates, all 9 agents, execution cadences, progressive RAG, error-first compression, model routing, eval telemetry, and prompt cookbook |
| **[Free OSS DevSecOps & Observability Stack](./docs/DEVSECOPS_STACK.md)** | Every free security/quality/SBOM/license/mutation/DAST tool, pinned versions, fail-closed `AI_SDLC_STRICT_CI`, and Grafana + Loki + Prometheus + Tempo + Alloy setup |
| **[Cloud & Higher-Environment Deployments](./docs/CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md)** | Configuring GCP (Cloud Run/GKE), AWS (ECS/App Runner/EKS), Azure (Container Apps/AKS), Helm, Terraform, Pulumi, and SSH rollback deployments |
| **[Portability & Cloud Agents](./docs/PORTABILITY_AND_CLOUD_AGENTS.md)** | Porting to Claude Code / Codex / Cursor / Gemini CLI and running headless agents in cloud CI with async PR Human Gates |
| **[AI Architecture & Code Structure](./docs/AI_ARCHITECTURE.md)** | Clean Architecture, CQRS read/write segregation, OOP/SOLID, `SA1402`, and multi-tenant boundaries ([Code Structure](./docs/CODE_STRUCTURE.md), [DDD/DB](./docs/DATABASE_DESIGN_DDD.md)) |
| **[Testing, Security & Operations](./docs/TESTING_AND_QUALITY.md)** | 4-tier Test Pyramid, Reqnroll BDD, Coverlet branch gates, [Security Threat Model](./docs/SECURITY.md), [Deployment & Operations](./docs/DEPLOYMENT_AND_OPERATIONS.md) |
| **[Architecture Decision Records (`docs/adr/`)](./docs/adr/0003-hardening-parity-tiered-gates-and-observability.md)** | Immutable engineering rationale behind stack choices, zero-warnings policy, and pipeline hardening |

### Kit Self-Test
```bash
python3 -W error::DeprecationWarning -m unittest discover -s ai-automations/tests -v
```
