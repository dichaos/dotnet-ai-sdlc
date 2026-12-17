---
name: ai-sdlc
description: >-
  Master end-to-end .NET AI-SDLC pipeline skill (Risk-Tiered Track S/M/L).
  Drives Stage 0 (ADR & Gate 0) -> Gate 1 (4-Tier Test Pyramid & SHA-256 locks)
  -> Token-Optimized Dev Triad (max 5 cycles) -> Gate 2 (verified diff & HTML
  release report).
---

# Master .NET AI-SDLC Pipeline Skill (`ai-sdlc`)

Activate on *"Use `<File>.md` through my AI-SDLC"* or any code/infra change governed by `.agents/rules/mandatory-ai-sdlc.md`.

## Execution Mode & Token Discipline (Default: Lean Single-Session)
- **Risk-Tiered Track Selection:**
  - **Track S (Docs/Chore/Cosmetic):** Lint + existing tests -> **Gate 2**.
  - **Track M (Bug Fix / Local Refactor):** Regression test lock (**Gate 1**) -> Dev Triad -> **Gate 2**.
  - **Track L (Feature / API / Schema / Auth / Infra — Default):** Full **Gate 0 -> Gate 1 -> Dev Triad -> Gate 2**.
- **Lean Mode (Default, ~60-80% lower tokens):** Execute all stages in the current session using **1-call `get_feature_context_bundle`** on `codebase-rag`, direct 0-token CLI gates (`triad_evaluator.py --require-locks` + `run_local_devsecops.py --skip-dast`), and `compact_diagnostics` on retry.
- **Isolated Subagent Mode (Opt-In):** Use `flash` for `QA-spec-agent` / Cycle-1 `triad-enricher-agent`, `inherit`/`pro` for `triad-fixer-agent` (reused via `send_message`), and **never** spawn LLM subagents for deterministic CLI scripts. Keep static instructions at top and volatile diffs/errors at bottom for prompt caching.
- **Human Gates required by the active track are NEVER skipped or auto-approved.**

## Pipeline Stages (Track L)
1. **Stage 0 — Human Gate 0 (Architecture & ADR):**
   - Read input spec; call `get_feature_context_bundle` on `codebase-rag`.
   - Draft/update `docs/PRD.md`, `docs/backlog.md`, and `docs/adr/XXXX-*.md` (publish ADR as a `UserFacing: true` artifact).
   - **STOP** and ask the user to approve, revise, or abort before writing code.
2. **Stage 2A — Human Gate 1 (4-Tier Test Pyramid & SHA-256 Locks):**
   - Follow [QA-spec-agent.md](../../agents/QA-spec-agent.md) to draft Unit, Integration/Contract, Architecture, and uncapped Reqnroll `.feature` specs (`Unit >= Integration >= BDD`) + Gate-1 plan JSON.
   - Publish as a `UserFacing: true` artifact and **STOP** for explicit approval. Persist any `#ai-pin` feedback via `record_living_memory_decision`.
   - Lock both hashes:
     ```bash
     python3 ai-automations/orchestration/triad_evaluator.py --lock-feature <path.feature>
     python3 ai-automations/orchestration/triad_evaluator.py --lock-plan <gate1-plan.json>
     ```
3. **Stage 2B — Bounded Dev Triad (Max 5 Cycles):**
   - Execute [dev-triad](../dev-triad/SKILL.md): AST-hook guarded implementation -> `triad_evaluator.py --require-locks` (feed only `compact_diagnostics` on failure) -> full `static-analysis.{sh,ps1}` + `run_local_devsecops.py --skip-dast` + `run-license-check.py`.
   - Inspect `.agents/.metrics/triad-runs.jsonl` anytime via `python3 ai-automations/scripts/agent_metrics_summary.py`.
4. **Stage 2C — Human Gate 2 (Verified Diff & Release Report):**
   - Present `git diff --stat`, pyramid counts, coverage, and security status; **STOP** for explicit signoff before committing, pushing, or deploying.
   - After signoff, generate and open `deployments/reports/<YYYY-MM-DD>/release-report.html`.
