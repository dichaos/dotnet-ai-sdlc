# Autonomous Development Triad Workflow (.NET Zero-Code AI-SDLC)

## 1. Objective
Delivers vertical `.NET` backend + optional React SPA features, bug fixes, and refactors behind **Dual Human-in-the-Loop Gates**:
1. **Human Gate 0**: Draft/update ADR under `docs/adr/` and pause for explicit approval.
2. **Human Gate 1**: `QA-spec-agent` proposes the complete **4-Tier Test Pyramid** (Unit, Integration/Contract, Architecture, Reqnroll `.feature` BDD) -> User approves -> lock BOTH `.feature` (`triad_evaluator.py --lock-feature`) and `.agents/triad-gate1-plan.json` (`triad_evaluator.py --lock-plan`).
3. **Bounded Triad Loop (Max 5 Cycles)**: Enricher/Grounding (via `codebase-rag`) -> Fixer (PreToolUse Tree-Sitter AST Hook) -> Deterministic Evaluator (`triad_evaluator.py` + `run_local_devsecops.py --skip-dast`).
4. **Human Gate 2**: Verified diff + green report review before committing or deploying via `deployments/ci-gate.sh`.
