---
name: dev-triad
description: >-
  Orchestrates the token-optimized .NET Dev Triad (Gate 1 SHA-256 locks ->
  Enricher -> AST-Guarded Fixer -> 0-Token CLI Evaluator & Security Gate, max 5
  cycles -> Gate 2 diff signoff).
---

# Autonomous Dev Triad Skill (`dev-triad`)

Coordinates the bounded implementation loop with **minimum token overhead** and **100% deterministic verification**.

## Complexity-Based Model Routing & Prompt-Cache Hygiene
| Role / Stage | Execution Engine / Model | Token Discipline |
| :--- | :--- | :--- |
| **QA Spec / Cycle-1 Enricher** | `flash` (or Lean Single-Session) | Call `get_feature_context_bundle` **once** (<=2k tokens); hydrate via `get_chunk` only when needed. |
| **Fixer / Cycle 2+ Root Cause** | `inherit` / `pro` | Reuse the **same** Fixer via `send_message` across retries; append volatile `compact_diagnostics` at the **bottom** to preserve prompt-cache prefix hits. |
| **Evaluator & SAST/SCA Gate** | **0-Token Direct CLI** (`run_command`) | Never spawn LLM subagents for `triad_evaluator.py` or `run_local_devsecops.py`. |

## Execution Lifecycle
1. **Phase A — Human Gate 1 (4-Tier Test Pyramid & Locks):**
   - Draft Unit, Integration/Contract, Architecture, and uncapped Reqnroll `.feature` spec (`QA-spec-agent.md`), pause for approval, then lock BOTH hashes:
     ```bash
     python3 ai-automations/orchestration/triad_evaluator.py --lock-feature <feature.feature>
     python3 ai-automations/orchestration/triad_evaluator.py --lock-plan <gate1-plan.json>
     ```
2. **Phase B — Bounded Triad Loop (Max 5 Cycles):**
   - *Cycle 1:* Ground once via `get_feature_context_bundle` (or freeze a shared snapshot for multi-agent work via `materialize_ticket_context_bundle`) -> implement within `allowed_files` (physically checked by `pre_write_ast_gate.py`).
   - *Verify (0-Token CLI):* Run `python3 ai-automations/orchestration/triad_evaluator.py --require-locks --check-harness-integrity --ticket-id <slug>`. If `all_green == false`, feed **only `compact_diagnostics.summary`** (<=400 tokens) to Cycle `N + 1`.
   - *Pre-Gate-2 Security (0-Token CLI, once tests pass):* Run `python3 ai-automations/orchestration/run_local_devsecops.py --skip-dast` (and optionally `run_clean_room_validation.py` for clean-room isolation). If findings exist and `cycle < 5`, feed only exact failing findings back to Cycle `N + 1`.
   - *Escalation Cap:* If Cycle 5 fails (`cycle_budget.exceeded == true`), write `deployments/reports/triad/escalation-report.md` and **HALT**.
3. **Phase C — Human Gate 2 (Verified Diff Signoff):**
   - Present `git diff --stat`, cycle count, test/coverage/security summary, and pause for explicit signoff before commit/push.
   - Compile HTML report: `python3 deployments/reports/collate-report.py --repo-root . --report-dir deployments/reports/<YYYY-MM-DD> --open`.
