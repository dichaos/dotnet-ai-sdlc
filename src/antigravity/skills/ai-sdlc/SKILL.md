---
name: ai-sdlc
description: >-
  Master end-to-end .NET AI-SDLC pipeline skill. Activate whenever the user
  asks to run or use a Markdown feature/idea file through the AI-SDLC (e.g.,
  "Use MyFeature.md through my AI-SDLC"). Drives Stage 0 (PRD & ADR alignment)
  -> Human Gate 0 -> 4-Tier QA Test Pyramid & Reqnroll Spec & Human Gate 1
  (SHA-256 locks) -> Bounded Dev Triad (Enricher -> Fixer -> Evaluator ->
  SAST/SCA/License, max 5 cycles) -> Human Gate 2 (diff signoff & HTML test
  report).
---

# Master .NET AI-SDLC End-to-End Pipeline Skill

When the user says:
> *"Use `MyFeature.md` through my AI-SDLC"* (or *"Run `<path>.md` through my AI-SDLC"*)
> *"Use `MyFeature.md` through my AI-SDLC (lean)"* — activates **Lean Single-Session Mode** (default for 60-80% lower token usage).

### Execution Modes (Permanent Low-Token Default)
- **Lean Single-Session Mode (PERMANENT DEFAULT)**:
  - Execute **all stages directly inside the current session** without cold-starting separate subagents (`QA-spec-agent`, `enricher`, `fixer`, `evaluator`, `sec-sast-sca`).
  - Preserves **100% of safety & quality gates**: **Human Gate 0**, **Human Gate 1** + `triad_evaluator.py --lock-feature` SHA-256 lock + `triad_evaluator.py --lock-plan` 4-Tier Test Pyramid Plan lock, PreToolUse Tree-Sitter AST hook, bounded 5-cycle fix/verify loop running `triad_evaluator.py` + `run_local_devsecops.py --skip-dast` directly via shell (only reading compact JSON summaries / failing lines), and **Human Gate 2** diff signoff before committing/pushing.
  - Stage checks: during retry cycles `1..N`, run targeted build + feature BDD tests; run the **full repo regression suite** + SAST/SCA/License Compliance **once** right before Human Gate 2.
  - Keep Stage 0 delta-focused, **do NOT cap BDD scenarios** — cover all acceptance behaviors thoroughly while growing lower-level Unit and Integration tests so every change forms a true pyramid (`Unit >= Integration >= BDD`).
- **Full Subagent Triad Mode** (when user explicitly requests isolated subagents):
  - Pass `Model: "flash"` for `QA-spec-agent` and `triad-enricher-agent`.
  - **Reuse the same Fixer subagent across retry cycles via `send_message`** instead of cold-starting a new Enricher + Fixer on Cycle 2+.
  - **Never spawn LLM subagents for deterministic CLI gates**: run `triad_evaluator.py` and `run_local_devsecops.py --skip-dast` directly via `run_command`.
- **Human Gates 0, 1, and 2 are ALWAYS mandatory** in every mode — never auto-approve or skip them.

Execute the complete lifecycle below in order, **always pausing to ask the user for explicit input at every Human Gate** (use `ask_question` when available, or stop and wait for their reply).

---

## Stage 0 — Architecture & Specification Gate (Human Gate 0)
1. Read the user's input file (e.g., `MyFeature.md`).
2. Call `search_hybrid_rag` on `codebase-rag` (`category="prd-specification"` and `category="architecture-doc"`) to ground against `docs/PRD.md`, `docs/AI_ARCHITECTURE.md`, and `docs/adr/`.
3. **DO NOT write application source code yet.**
   - Summarize how `MyFeature.md` aligns with `docs/PRD.md`, **CQRS + OOP + SOLID** (segregated read `I*Queries` vs write commands, OOP encapsulation/abstraction/composition/polymorphism, EF Core, 1 type per file `SA1402`, constructor DI, Grafana/Loki structured logging & Prometheus metrics).
   - Update/create `docs/PRD.md`, `docs/backlog.md`, and add a new ADR under `docs/adr/` if architectural decisions are introduced.
4. **🛑 PAUSE AT HUMAN GATE 0 — Open ADR in Side Panel & Ask the User for Input:**
   - **MANDATORY**: Publish the drafted ADR as a `UserFacing: true` artifact in `<Artifact Directory Path>/adr-XXXX.md` so it opens automatically in the side panel for the user to inspect.
   - Present a concise summary of the blueprint/PRD alignment and ask the user:
     - **Approve & proceed to Stage 2A (QA Test Pyramid & BDD Spec)**
     - **Request changes to the architecture / PRD / backlog**
     - **Abort pipeline**
   Do NOT proceed until the user explicitly approves.

---

## Stage 1 — Local Memory Grounding & Physical AST Guardrails (Automatic)
- All downstream stages query `codebase-rag` (`search_hybrid_rag` & `get_canonical_exemplar`) before planning or coding.
- Every `write_file` / `edit_file` is physically guarded by `.agents/hooks.json` (`ai-automations/hooks/pre_write_ast_gate.py`).

---

## Stage 2A — QA Full Test Pyramid Specification & Human Gate 1
1. Load [QA-spec-agent.md](../../agents/QA-spec-agent.md) (directly in Lean Mode or as a subagent) with `MyFeature.md` and the approved `docs/` context.
2. Draft the complete **4-Tier Test Pyramid Specification**:
   - **Unit Tests (Base — widest tier):** Exhaustive domain, algorithm, boundary, validator, and optional hook/utility/component unit tests.
   - **Integration & Contract Tests (Middle):** EF Core query/command, `WebApplicationFactory` HTTP contract, auth/tenant scope, real-time push, external adapter, and optional frontend page-level (`src/pages/__tests__/`) integration tests.
   - **Architecture Tests:** `*.Architecture.Tests` additions (or explicit `na_reason` if no architectural boundaries change).
   - **BDD / Acceptance (Apex — uncapped):** Comprehensive Reqnroll Gherkin `.feature` file tagged `@automated @reqnroll @dev_triad` (never artificially cap BDD scenarios; grow Unit & Integration tiers to preserve a true pyramid).
3. **🛑 PAUSE AT HUMAN GATE 1 — Open 4-Tier Test Pyramid Spec in Side Panel & Ask the User for Input:**
   - **MANDATORY**: Publish the complete 4-tier Test Pyramid Specification (Pyramid Distribution Summary table, Unit/Integration/Architecture test matrices, and Reqnroll Gherkin `.feature` scenarios) as a `UserFacing: true` artifact in `<Artifact Directory Path>/gate1-test-pyramid-spec.md` so it opens directly in the side panel for the user to review.
   - Ask the user:
     - **Approve 4-tier Test Pyramid Spec, lock `.feature` + Test Pyramid Plan SHA-256 hashes & start the Dev Triad**
     - **Refine / add test cases across any tier** (if chosen, persist any reusable `#ai-pin` rule via `record_living_memory_decision`, revise the plan/`.feature`, and re-ask Gate 1)
     - **Abort pipeline**
4. Once approved, **lock BOTH the `.feature` hash AND the Gate-1 Test Pyramid Plan** so the Fixer can never weaken BDD scenarios or skip lower-level Unit/Integration tests (missing required tiers are a hard blocking failure in `triad_evaluator.py`):
   ```bash
   python3 ai-automations/orchestration/triad_evaluator.py --lock-feature <path-to-feature.feature>
   python3 ai-automations/orchestration/triad_evaluator.py --lock-plan <path-to-gate1-pyramid-plan.json>
   ```

---

## Stage 2B — Bounded Autonomous Dev Triad Loop (Max 5 Cycles)
Repeat for `cycle = 1..5`:
1. **Plan & Implement**:
   - *Lean Mode (default)*: Query `codebase-rag` once for needed symbols/exemplars, then implement directly (guarded by `.agents/hooks.json`).
   - *Subagent Mode*: On Cycle 1, invoke `triad-enricher-agent` (`Model: "flash"`, read-only), then invoke `triad-fixer-agent`. On Cycle 2+, reuse the existing Fixer via `send_message` with concise failure diagnostics.
2. **Targeted Build & Feature BDD Check (Direct Shell)**:
   - Run `python3 ai-automations/orchestration/triad_evaluator.py` directly via `run_command` and inspect the compact JSON summary. If `"all_green": false`, feed exact diagnostics to Cycle `cycle + 1`.
3. **Final Full Regression + SAST/SCA + License Compliance + Dependency Auto-Update Gate (Once Targeted Tests Pass)**:
   - Run `python3 ai-automations/orchestration/check_and_update_dependencies.py --auto-update --report-dir deployments/reports/<YYYY-MM-DD>`.
   - Run `python3 deployments/security-checks/run-license-check.py --repo-root . --report-dir deployments/reports/<YYYY-MM-DD>` (zero strong-copyleft gate).
   - Run the full repository regression test suite (`deployments/static-analysis/static-analysis.sh` or `.ps1`, ensuring **0 `.NET` warnings** via `TreatWarningsAsErrors=true`, **0 Oxlint warnings** if frontend exists, **0 Python deprecation warnings**, and **>= 90% coverage**) AND `python3 ai-automations/orchestration/run_local_devsecops.py --skip-dast` (Semgrep/Opengrep SAST + `csharp-solid-rules.yml` + Trivy/native `run-sca-scan.py` + `diff-cover` + license compliance).
   - If `"all_passed": true`, exit the loop and proceed to **Human Gate 2**.
   - If `"all_passed": false` and `cycle < 5`, feed only exact SAST findings, CVEs, license blocks, or uncovered lines back to Cycle `cycle + 1`.
4. If Cycle 5 fails, write `deployments/reports/triad/escalation-report.md` and **STOP** to ask the user for guidance.

---

## Stage 2C — Verified Diff Signoff (Human Gate 2)
1. Run `git diff --stat` and `git diff` and summarize:
   - Autonomous Triad cycles used
   - Gate-1 `.feature` + 4-Tier Test Pyramid Plan (`pyramid_passed`) SHA-256 integrity & Tree-Sitter AST status
   - **Test Pyramid Delta** (Unit / Integration / Architecture / BDD counts added & verified) + **Full Repository Regression Test Suite** status
   - **Semgrep/Opengrep SAST + Library SCA + License Compliance + Differential Coverage** status
2. **🛑 PAUSE AT HUMAN GATE 2 — Ask the User for Input:**
   Ask the user:
   - **Approve diff & commit to Git**
   - **Request revisions (re-enter Triad loop with feedback & optionally record `#ai-pin`)**
   - **Abort (leave changes uncommitted in working tree)**
3. Only after explicit user approval, commit cleanly to Git.
4. **MANDATORY Completion Report**: Compile and open the unified HTML release report (`python3 deployments/reports/collate-report.py deployments/reports/<YYYY-MM-DD> --open`) so the user immediately sees the full per-library test breakdown, Test Pyramid distribution, coverage, SAST & DAST check results, library security (SCA), outdated libraries/containers, and license compliance report in the browser. (For live runtime verification, run **Stage 4 DAST** via `Run Stage 4 DAST` / `sec-dast-agent.md`; for remote deployments, always execute through `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` without skipping docs sync, tests, or security checks.)
