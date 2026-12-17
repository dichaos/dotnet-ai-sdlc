## Summary
<!-- Describe what changed, which ADR (docs/adr/) governs it, and any deployment/config impact. -->

## AI-SDLC Quality & Security Gate Checklist
- [ ] **Human Gate 0 (ADR)**: ADR drafted/updated under `docs/adr/` and explicitly approved.
- [ ] **Human Gate 1 (4-Tier Test Pyramid)**: Unit + Integration/Contract + Architecture + Reqnroll BDD `.feature` approved and locked (`triad-gate1.lock.json` & `triad-gate1-plan.lock.json`).
- [ ] **Zero Compiler / Linter Warnings**: `dotnet build -p:TreatWarningsAsErrors=true`, Oxlint `--deny-warnings` (if frontend exists), and Python `-W error::DeprecationWarning` pass cleanly.
- [ ] **Coverage & Tests**: Full repository test suite passes with >= 90% per-assembly line coverage (`coverage-summary.json`).
- [ ] **Security & Compliance**: Semgrep/Opengrep SAST, NuGet/npm/Trivy SCA, Zero-Copyleft License Audit, `.NET` LTS Freshness, and OWASP ZAP DAST (when API is live) pass cleanly.
- [ ] **Observability (Grafana + Loki + Prometheus)**: Structured logging (`Serilog.Sinks.Grafana.Loki` or OTLP via Grafana Alloy) + Prometheus alerts/metrics reviewed.

## Reviewer AI Memory Instructions
> Use inline PR review tags to permanently teach the `codebase-rag` Living Memory store:
> - `#ai-pin: <rule>` — Enforce an architectural or package-version rule across future AI edits.
> - `#ai-ignore: <signature>` — Mark a verified benign warning/log/framework item as safe to suppress.
