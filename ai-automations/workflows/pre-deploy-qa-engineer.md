# Stage 0c: Pre-Deploy QA Engineer Workflow (4-Tier Test Pyramid)

## 1. Objective
Verifies the full **4-Tier `.NET` Test Pyramid** (Unit, Integration/Contract, Architecture, Reqnroll BDD + optional Frontend Vitest) prior to Stage 1 builds.

## 2. Steps
1. Read `ai-automations/rules/devsecops.config.json` to inspect discovered `.sln` and test project paths.
2. Audit recent feature diffs (`prepare_qa_agent_prompt.py`) to confirm Unit, Integration, and BDD coverage exist without optimistic fallback assertions (`RAG-ERR-001`).
3. Confirm `coverlet.runsettings` excludes test/generated assemblies and maintains >= 90% per-assembly line coverage.
