---
trigger: always_on
description: Mandates that every change of any kind in this .NET repository automatically executes through the AI-SDLC and Dev Triad pipeline with all 3 mandatory Human Gates and unskipped CI/CD quality gates.
---

# Mandatory AI-SDLC & Dev Triad Policy (Always On)

**Every change of any kind** requested by the user in this repository — including new features, bug fixes, UI tweaks, refactors, configuration/script updates, database/API changes, and test updates — **MUST automatically run through the AI-SDLC (`ai-sdlc`) and Dev Triad (`dev-triad`) pipeline**, even when the user does not explicitly mention "AI-SDLC" or "Dev Triad".

*(Pure read-only questions, explanations, or read-only diagnostics that make zero code/config/infrastructure changes do not require the pipeline.)*

## Non-Negotiable Lifecycle for Every Change
1. **Stage 0 — Architecture & Specification Gate (Human Gate 0)**
   - Ground against `docs/PRD.md`, `docs/AI_ARCHITECTURE.md`, and `docs/adr/`.
   - Draft or update a concise ADR under `docs/adr/` describing the change.
   - **STOP and ask for explicit user approval (Human Gate 0)** before writing any source code.
2. **Stage 2A — QA Full Test Pyramid Specification & SHA-256 Locks (Human Gate 1)**
   - Draft the complete **4-Tier Test Pyramid Specification** (Unit, Integration/Contract, Architecture, and uncapped Reqnroll Gherkin `.feature` spec) so every change grows a true pyramid (`Unit >= Integration >= BDD`) without capping BDD coverage.
   - **STOP and ask for explicit user approval (Human Gate 1)**.
   - Once approved, lock BOTH the `.feature` SHA-256 hash (`python3 ai-automations/orchestration/triad_evaluator.py --lock-feature <path>`) AND the Gate-1 Test Pyramid Plan (`python3 ai-automations/orchestration/triad_evaluator.py --lock-plan <plan.json>`).
3. **Stage 2B — Bounded Dev Triad Execution (Max 5 Cycles)**
   - Execute the **Dev Triad** (Enricher / Architecture Grounding -> Fixer Implementation guarded by `.agents/hooks.json` Tree-Sitter AST checks -> Deterministic Evaluator).
   - Implement ALL approved tiers from the locked Test Pyramid Plan (Unit + Integration + Architecture + SA1402-compliant C# BDD step definitions).
   - Verify: Gate-1 `.feature` SHA-256 lock intact, Gate-1 Test Pyramid Plan intact & satisfied (`pyramid_passed: true`, hard blocking failure if Unit/Integration tiers are missing), Tree-Sitter AST clean, **0 `.NET` compiler/analyzer/NuGet warnings** (`TreatWarningsAsErrors=true`), **0 Oxlint warnings** (`--deny-warnings` if frontend exists), **0 Python deprecation warnings**, full `.NET` (+ optional frontend) regression suite (`0` failures), coverage gate (>=90% per assembly & diff), SCA (`0` blocking vulns), Zero-Copyleft License Compliance (`0` blocked packages), and Semgrep/Opengrep SAST (`0` blocking findings).
4. **Stage 2C — Verified Diff Sign-Off (Human Gate 2)**
   - Present the verified diff and test/coverage/security results (and compile the HTML release report via `collate-report.py`).
   - **STOP and ask for explicit user approval (Human Gate 2)** before committing, pushing, or deploying.
5. **Mandatory Remote Deployment Policy**
   - All remote deployments MUST run through `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` with **zero skips** (`SKIP_DOCS_SYNC`, `SKIP_TESTS`, `SKIP_STATIC_ANALYSIS`, `SKIP_BACKEND`, `SKIP_FRONTEND`, `SKIP_SECURITY`, `SKIP_SCA`, `SKIP_SEMGREP` are strictly forbidden).
   - Pre-deploy `collate-report.py --fail-on-gate` MUST evaluate to `Release Gate: PASSED` before Stage 3 deployment executes, and open the compiled HTML report in the default browser at completion.
