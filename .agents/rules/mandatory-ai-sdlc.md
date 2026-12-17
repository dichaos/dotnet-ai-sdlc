# Mandatory AI-SDLC & Dev Triad Policy (Risk-Tiered, Always On)

Every code, infrastructure, or pipeline change in this repository runs through the AI-SDLC (`ai-sdlc`) and Dev Triad (`dev-triad`) pipeline using **Risk-Tiered Change Tracks** so engineering rigor scales with blast radius without causing gate fatigue.

*(Pure read-only questions, explanations, or read-only diagnostics require zero gates.)*

## Risk-Tiered Change Tracks

| Track | Scope Examples | Gate 0 (ADR) | Gate 1 (Test Lock) | Dev Triad & CI Checks | Gate 2 (Diff Sign-Off) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Track S** *(Low Risk)* | Docs, comments, typo fixes, cosmetic CSS/copy tweaks | Skip | Skip | Existing lint + regression tests (`0` warnings) | **Mandatory** before commit/push |
| **Track M** *(Medium Risk)* | Localized bug fixes, small internal refactors (no API/schema/auth boundary change) | Optional (skip if no boundary change) | **Mandatory** regression Unit/Integration test plan lock | Bounded Dev Triad (AST hook, `0` warnings, >=90% coverage, SAST/SCA) | **Mandatory** before commit/push |
| **Track L** *(High Risk — Default)* | New features, API endpoints, DB schema, auth/PBAC, multi-tenancy, infra/CI changes | **Mandatory** ADR in `docs/adr/` | **Mandatory** full 4-Tier Test Pyramid Spec (Unit >= Integration >= BDD) + `.feature` & plan SHA-256 locks | Full Dev Triad (max 5 cycles) + `triad_evaluator.py --require-locks` + SAST/SCA/SBOM/License | **Mandatory** verified diff + HTML report before commit/push/deploy |

## Non-Negotiable Rules Across All Tracks
1. **Never Auto-Approve Required Human Gates**: Pause explicitly at every gate required by the change's track (defaulting to **Track L** whenever scope is ambiguous).
2. **Fail-Closed Deterministic Verification**:
   - Tree-Sitter Pre-Write AST Hook (`.agents/hooks.json` -> `ai-automations/hooks/pre_write_ast_gate.py`) intercepts both `write_file` and `edit_file` (including multi-edit `Edits[]`).
   - **0 `.NET` compiler/analyzer/NuGet warnings** (`TreatWarningsAsErrors=true`, including `CA1001`/`CA1501`/`CA1502`/`CA1506`), **0 Oxlint warnings**, **0 Python deprecation warnings**, non-zero executed tests, per-assembly line & branch coverage gates, transitive Zero-Copyleft license check, and Semgrep/Opengrep OWASP+SOLID SAST.
3. **Mandatory Remote Deployment Policy**:
   - All remote deployments MUST run through `deployments/ci-gate.sh` or `deployments/ci-gate.ps1` with **zero skipped gates**.
   - Pre-deploy `collate-report.py --fail-on-gate` MUST evaluate to `Release Gate: PASSED` before Stage 3 deployment executes.
