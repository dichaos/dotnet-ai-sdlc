# Zero-Code AI Development Guide (.NET + Grafana/Loki)

Software engineers operate as **Architectural Directors and Verification Operators** rather than manual typists:

1. **Specify Intent in Markdown**: Drop a feature idea into `MyFeature.md` and type:
   > *"Use `MyFeature.md` through my AI-SDLC"*
2. **Human Gate 0 (Architecture & ADR)**: Review `docs/PRD.md`, `docs/backlog.md`, and the drafted `docs/adr/XXXX-*.md` in the side panel before any code is written.
3. **Human Gate 1 (4-Tier Test Pyramid & Reqnroll BDD)**: Review the proposed Unit, Integration, Architecture, and Reqnroll Gherkin `.feature` specification; approve to lock BOTH `.feature` and `.agents/triad-gate1-plan.json` via SHA-256.
4. **Autonomous Dev Triad (Max 5 Cycles)**: Enricher (RAG grounded) -> Fixer (Tree-Sitter AST pre-write hook) -> Evaluator (Build + 0 Warnings + Pyramid Gate + BDD + Full Repo Tests) -> Sec SAST/SCA/License Gate.
5. **Human Gate 2 & HTML Release Report**: Review the verified `git diff` and open `deployments/reports/latest-release.html` in the browser before committing or deploying via `deployments/ci-gate.sh`.
