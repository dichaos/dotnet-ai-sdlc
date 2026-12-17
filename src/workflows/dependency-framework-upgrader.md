# Dependency & .NET LTS Framework Upgrader Workflow

## 1. Objective
Keeps NuGet packages, frontend npm packages, `.NET` SDK/Runtime LTS cycles, and Docker base images current while honoring `#ai-pin` constraints in `codebase-rag`.

## 2. Steps
1. Execute `python3 ai-automations/orchestration/check_and_update_dependencies.py --json`.
2. Query `codebase-rag` (`search_hybrid_rag` for `dependency-pinning-rules`) before proposing upgrades.
3. Never bump major framework/DB packages without Human Gate 0 ADR approval.
4. Verify zero warnings, full test pyramid pass, and zero-copyleft compliance via `deployments/ci-gate.sh --skip-deploy`.
