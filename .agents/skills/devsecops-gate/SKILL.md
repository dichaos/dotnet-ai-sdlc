---
name: devsecops-gate
description: >-
  Runs Stage 4 DAST (via sec-dast-agent.md using OWASP ZAP OpenAPI scanning
  against the locally running .NET API), optionally runs the full local
  DevSecOps gate (Semgrep SAST + Trivy/native SCA + License Compliance + ZAP DAST
  + diff-cover), routes findings into dev-triad, and persists #ai-pin /
  #ai-ignore Living Memory decisions into codebase-rag.
---

# Stage 4 — Local DevSecOps & Living Memory Skill

## Custom Security Agent Files
- **Inside-Triad Static Security, License & Library SCA Agent:** [sec-sast-sca-agent.md](../../agents/sec-sast-sca-agent.md) *(runs automatically inside `dev-triad` before Human Gate 2)*
- **Stage 4 Live DAST Agent:** [sec-dast-agent.md](../../agents/sec-dast-agent.md) *(runs against the locally running ASP.NET Core API)*

## Mode 1 — Stage 4 DAST (Live Running Application)
1. Ensure your `.NET` API is running locally (checking `health_url` / `openapi_url` in `ai-automations/rules/devsecops.config.json`, e.g. `http://localhost:5000/health` and `http://host.docker.internal:5000/swagger/v1/swagger.json`).
2. Load [sec-dast-agent.md](../../agents/sec-dast-agent.md) and run Stage 4 DAST:
   ```bash
   python3 ai-automations/orchestration/run_local_devsecops.py \
     --config ai-automations/rules/devsecops.config.json \
     --skip-sast --skip-sca --skip-coverage --skip-license --skip-deps
   ```
3. Cross-check findings against `codebase-rag` (e.g., `RAG-SEC-001` for `/health`). If actionable High/Medium alerts exist, route them back into **`dev-triad`**, then re-run Stage 4 DAST until green.

## Mode 2 — On-Demand Full Audit (SAST + SCA + License + DAST + Diff-Cover)
Run all gates together anytime:
```bash
python3 ai-automations/orchestration/run_local_devsecops.py \
  --config ai-automations/rules/devsecops.config.json \
  --custom-rules ai-automations/rules/custom-architecture.yml \
  --coverage-xml deployments/reports/coverage.cobertura.xml \
  --min-coverage 90
```
*(For full release gating and remote deployment, always execute `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` per `deploy-via-ci-gate`.)*

## Mode 3 — Recording Living Memory (`#ai-pin` / `#ai-ignore`)
Whenever the human reviewer posts an `#ai-pin` or `#ai-ignore` instruction:
1. Call MCP tool `record_living_memory_decision(tag_type, target, rule_summary, rationale)` on `codebase-rag` (writes to `docs/decisions/` and immediately re-indexes RAM), or `record_rag_decision(...)` when adding structured regex/pattern entries to `ai-automations/rag/index.json`.
2. Confirm the created file path and updated chunk count.
3. To retire an obsolete rule later, set `- **Status**: Superseded` in that markdown file — `codebase-rag` automatically excludes superseded rules on its next `mtime` refresh.
