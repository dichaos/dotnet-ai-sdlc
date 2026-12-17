# Stage 0a: Pre-Deploy Documentation Sync Workflow

## 1. Objective
Ensures `docs/` (`AI_ARCHITECTURE.md`, `CODE_STRUCTURE.md`, `DEPLOYMENT_AND_OPERATIONS.md`, `docs/adr/`, `README.md`) stays synchronized with merged code changes prior to release.

## 2. Steps
1. Inspect recent git commits (`prepare_docs_sync_prompt.py`).
2. Compare API/architecture changes against `docs/` and query `codebase-rag`.
3. Verify any new ADRs under `docs/adr/` match implemented endpoints, observability dashboards, and configs.
4. Stage documentation-only updates without touching production code.
