# ADR-0001: .NET Clean/Modular Architecture, CQRS, SOLID & Grafana/Loki Observability

- **Status**: Accepted
- **Date**: 2026-12-17
- **PRD References**: `F01`, `N01`–`N05`

## Context
Every `.NET` project built under the Local AI-SDLC Starter Kit needs clear architectural boundaries so autonomous AI agents generate clean, maintainable, zero-warning code with deterministic observability.

## Decision
1. **OOP & SOLID (`SA1402` / `.editorconfig` / `Directory.Build.props`)**: Strictly 1 top-level C# type per file matching the filename, `TreatWarningsAsErrors=true`, segregated interfaces injected via constructor DI.
2. **CQRS Read/Write Separation**: Read queries (`*Queries.cs` / `*QueryHandler.cs`) depend on read-only contexts; mutations live in dedicated command handlers. Controllers never inject concrete `DbContext`.
3. **Observability**: Every `.NET` host ships structured logs to **Grafana Loki** (via `Serilog.Sinks.Grafana.Loki` or OTLP -> Grafana Alloy) and exposes Prometheus `/metrics` + `/health`.
4. **Local Zero-Cost Verification**: Enforce architecture boundaries via `*.Architecture.Tests`, Tree-Sitter AST hooks, Semgrep/Opengrep, Trivy/native SCA, License Compliance, OWASP ZAP DAST, and unified HTML release reports.
