# Testing Strategy & Quality Gates

The verification pyramid combines fast static analysis, Roslyn `TreatWarningsAsErrors=true`, architectural fitness assertions, unit tests, integration/contract tests, uncapped Reqnroll Gherkin BDD scenarios, optional frontend Vitest/Playwright E2E tests, and `>= 90%` per-assembly & diff coverage enforcement.

- **Security SCA, SAST, License & DAST Gates**: [docs/SECURITY.md](SECURITY.md)
- **CI/CD Orchestration & Release Reports**: [docs/DEPLOYMENT_AND_OPERATIONS.md](DEPLOYMENT_AND_OPERATIONS.md)

---

## 1. The 4-Tier Testing Pyramid

| Tier | Scope | Tooling | Execution Boundary |
| :--- | :--- | :--- | :--- |
| **1. Unit (Base — Widest)** | Domain invariants, value objects, calculators, validators, mappers, UI utils/hooks | xUnit (+ Vitest for frontend) | Pure in-memory, injected `TimeProvider`, millisecond execution |
| **2. Integration & Contract** | EF Core / PostgreSQL queries & commands, `WebApplicationFactory` HTTP endpoints, auth/RBAC, brokers | xUnit + Testcontainers / `WebApplicationFactory` | Real serialization, auth policies, SQL behavior (`*IntegrationTests`, `*ControllerTests`, `*QueryTests`, `*CommandTests`) |
| **3. Architecture** | Assembly isolation, controller conventions, DIP, read/write segregation | `*.Architecture.Tests` (xUnit + Reflection / NetArchTest) | Runs on every `dotnet test` invocation |
| **4. BDD / Acceptance (Apex — Uncapped)** | End-to-end Gherkin business workflows & browser E2E journeys | Reqnroll + xUnit (+ Playwright POM) | `.feature` files locked at Human Gate 1 via SHA-256 (`--lock-feature` & `--lock-plan`) |

---

## 2. Static Analysis, Zero-Warnings & Coverage Gates

Orchestrated by `deployments/static-analysis/static-analysis.sh` and `static-analysis.ps1`:
1. **Roslyn Analyzers** (`.editorconfig` + `Directory.Build.props`): `TreatWarningsAsErrors=true`, `SA1402` (1 type per file), `SA1649`, `CA1502` (complexity `<= 20`), `CA1506` (coupling `<= 30`), `CA1501` (inheritance `<= 4`).
2. **Semgrep / Opengrep SOLID Rules** (`deployments/static-analysis/csharp-solid-rules.yml`): Blocks multi-class files, `DbContext` in controllers, writes in query handlers, raw DB connections, and banned framework imports.
3. **Oxlint Frontend Linter** (`deployments/static-analysis/.oxlintrc.json`): Runs with `--deny-warnings` when a frontend SPA is configured.
4. **Coverage Quality Gate (`>= 90.0%`)** (`deployments/static-analysis/check-coverage.py`): Parses `coverage.cobertura.xml`, verifies **every production assembly** and **git-diff changed lines** meet `>= 90.0%` coverage, and writes `test-coverage.json`.
5. **Unified HTML Release Report** (`deployments/reports/collate-report.py`): Compiles `.trx`, `vitest-tests.json`, `test-coverage.json`, `semgrep-results.json`, `zap-api-report.json`, `dependency-vulnerabilities.json`, `dependency-updates.json`, `license-compliance.json`, and `production-config.json` into `deployments/reports/latest-release.html`.
