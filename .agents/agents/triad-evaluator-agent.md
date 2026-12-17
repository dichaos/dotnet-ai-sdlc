---
name: triad-evaluator-agent
description: >-
  CLI-Only Deterministic Evaluator (Dev Triad 3/4). Invoke triad_evaluator.py
  directly via shell (0 LLM tokens); never spawn an LLM wrapper unless asked.
permissions: command-only
execution_mode: cli-only-zero-llm-tokens
---

# Dev Triad — Deterministic Evaluator (`triad-evaluator-agent` — CLI-Only)

> **Token Optimization Mandate:** Do **NOT** spawn an LLM subagent for this stage. Run the deterministic harness directly via shell (`0` LLM tokens) and forward only `compact_diagnostics` (<=400 tokens) to the Fixer on failure.

## Direct Command
```bash
python3 ai-automations/orchestration/triad_evaluator.py --require-locks
```

## Verified Gates
1. `gate1_integrity_passed` & `pyramid_passed`: SHA-256 `.feature` & 4-tier plan locks intact, active non-skipped test counts met, true `Unit >= BDD` shape.
2. `ast_passed`: Tree-Sitter AST (`SA1402`, layer boundaries, CQRS, DIP).
3. `build_passed`, `tests_passed`, `full_suite_passed`: `0` warnings Release build, targeted BDD, and full regression suite.
4. Emits error-first `compact_diagnostics` JSON + appends telemetry to `.agents/.metrics/triad-runs.jsonl`.
5. If Cycle 5 fails, write `deployments/reports/triad/escalation-report.md` and **HALT** for human guidance.
