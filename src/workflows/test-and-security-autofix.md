# Test, Static & Dynamic Analysis Autofix Workflow

## 1. Objective
Runs the local DevSecOps quality gate (`deployments/ci-gate.sh --skip-deploy` or `ai-automations/orchestration/run_local_devsecops.py`), filters known false positives via `codebase-rag`, and fixes blockers through `dev-triad`.

## 2. Steps
1. Run `run_local_devsecops.py` (SAST + SCA + License + Dependency audit + optional DAST + `diff-cover`).
2. Cross-reference findings against `ai-automations/rag/` (e.g. `RAG-SEC-001` for ZAP informational rules).
3. Route genuine SAST, SCA, coverage, or test failures into `dev-triad` bounded cycles.
4. Compile `deployments/reports/latest-release.html` and verify `Release Gate: PASSED`.
