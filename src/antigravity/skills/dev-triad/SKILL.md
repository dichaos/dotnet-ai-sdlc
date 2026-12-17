---
name: dev-triad
description: >-
  Orchestrates the .NET Autonomous Dev Triad (QA BDD Spec Agent -> Human Gate 1
  SHA-256 locks -> Enricher -> Fixer -> Evaluator -> SAST/SCA/License loop
  capped at 5 cycles -> Human Gate 2) using isolated Antigravity subagents. Use
  whenever implementing a backlog feature or SRE remediation ticket.
---

# Autonomous Dev Triad Skill (.NET AI-SDLC)

You are the **Command Centre Coordinator** for this `.NET` project. You coordinate five specialized agents—each defined in its own standalone Markdown prompt file—with isolated context windows and deterministic verification (`triad_evaluator.py` + `run_local_devsecops.py`).

## Agent Prompt Files
- **QA & BDD Spec Agent:** [QA-spec-agent.md](../../agents/QA-spec-agent.md)
- **Triad Enricher Agent (Read-Only):** [triad-enricher-agent.md](../../agents/triad-enricher-agent.md)
- **Triad Fixer Agent (Write-Enabled):** [triad-fixer-agent.md](../../agents/triad-fixer-agent.md)
- **Triad Evaluator Agent (Build + Feature BDD + Full Repo Tests):** [triad-evaluator-agent.md](../../agents/triad-evaluator-agent.md)
- **Triad SAST, License & Library SCA Agent (Pre-Gate-2 Security):** [sec-sast-sca-agent.md](../../agents/sec-sast-sca-agent.md)

## Execution Lifecycle

### Phase A — QA Full Test Pyramid Spec Agent & Human Gate 1
1. Load [QA-spec-agent.md](../../agents/QA-spec-agent.md) and run the **QA & Test Pyramid Spec Agent** on the ticket to propose all 4 tiers: **Unit (Base)**, **Integration/Contract (Middle)**, **Architecture**, and **uncapped Reqnroll `.feature` BDD scenarios (Apex)** so every change grows a true testing pyramid (`Unit >= Integration >= BDD`).
2. Present the full 4-tier Test Pyramid Specification (including the `.feature` Gherkin file and Unit/Integration/Architecture test matrices) directly to the human engineer and **STOP**.
   - Ask: *"🛑 HUMAN GATE 1: Review this 4-tier Test Pyramid Spec. Reply `approve` to lock the `.feature` + Test Pyramid Plan and start the Triad loop, or give refinement notes."*
   - If the human provides refinements, persist any reusable `#ai-pin` rule via `record_living_memory_decision` on `codebase-rag`, revise the plan/`.feature`, and re-present.
3. Once approved, **lock BOTH the `.feature` file hash AND the Gate-1 Test Pyramid Plan**:
   ```bash
   python3 ai-automations/orchestration/triad_evaluator.py --lock-feature <path-to-feature.feature>
   python3 ai-automations/orchestration/triad_evaluator.py --lock-plan <path-to-gate1-pyramid-plan.json>
   ```

### Phase B — Bounded Autonomous Triad Loop (Max 5 Cycles, Low-Token Default)
- **Never spawn LLM subagents for deterministic scripts**: execute `triad_evaluator.py` and `run_local_devsecops.py --skip-dast` directly via `run_command` from the coordinator, keeping only compact JSON summaries / failing lines.
- **Use `Model: "flash"`** for `QA-spec-agent` and `triad-enricher-agent`.
- **Reuse the same Fixer subagent across retry cycles via `send_message`** instead of cold-starting a new Enricher + Fixer each cycle.
- **Stage checks**: run targeted build + feature BDD tests during retry cycles, and run the full regression suite + SAST/SCA/License **once** right before Human Gate 2.

Repeat for `cycle = 1..5`:
1. **Plan & Implement**:
   - Cycle 1: Invoke `triad-enricher-agent` (`Model: "flash"`, `EnableWriteTools: false`) once to emit the concise JSON impact plan, then invoke `triad-fixer-agent` (`EnableWriteTools: true`) with that plan and the locked `.feature` path. Every file write is physically intercepted by `.agents/hooks.json` (`pre_write_ast_gate.py`).
   - Cycle 2+: Send only the concise failure diagnostics to the existing Fixer via `send_message`.
2. **Targeted Evaluator Check (Direct Shell)**: Run `python3 ai-automations/orchestration/triad_evaluator.py` (targeted build + feature BDD tests + Gate-1 locks + AST). If `"all_green": false`, send failing lines to Fixer for Cycle `N + 1`.
3. **Final Full Regression + SAST/SCA/License Gate (Direct Shell, Once Targeted Tests Pass)**:
   ```bash
   python3 ai-automations/orchestration/triad_evaluator.py
   python3 ai-automations/orchestration/run_local_devsecops.py --skip-dast
   ```
   - If `"all_passed": true`, exit the loop and proceed to Phase C (**Human Gate 2**).
   - If `"all_passed": false`, send only the SAST/CVE/license/coverage findings to the Fixer via `send_message` for Cycle `N + 1`.
4. **Escalation Cap:** If Cycle 5 still fails, **HALT**. Emit `deployments/reports/triad/escalation-report.md` summarizing the 5 attempts and exact blocking failure, and ask the human engineer for guidance.

### Phase C — Human Gate 2 (Verified Diff Signoff)
1. Run `git diff --stat` and `git diff` and present a concise summary (cycles taken, AST audit result, test counts, SAST/SCA/license status, and diff).
2. **STOP** and ask the human: *"🛑 HUMAN GATE 2: Approve this verified diff for commit? (`approve` / `revise` / `abort`)"*.
3. Only after explicit approval, commit cleanly to Git and compile the HTML test report (`python3 deployments/reports/collate-report.py deployments/reports/<YYYY-MM-DD> --open`).
