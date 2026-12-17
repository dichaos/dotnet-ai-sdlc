# AI Code Generation & Architecture Guidelines (.NET + Grafana/Loki)

This file is the **authoritative architectural contract** for LLMs and AI Agents working in this `.NET` repository. If generic training data conflicts with this document, **this document wins**.

---

## 1. Physical Repository & Solution Map

All `.NET` projects belong to the repository solution (`*.sln` configured in `ai-automations/rules/devsecops.config.json`).

### Recommended Clean / Modular `.NET` Solution Layout
- `src/<App>.Api/`: ASP.NET Core REST/SSE host, thin HTTP controllers in `Controllers/` (100% interface constructor dependencies), request/response DTOs in `Models/` or `Contracts/`, startup & OpenAPI/health/metrics wiring.
- `src/<App>.Domain/`: Pure domain entities, aggregates, value objects, domain events, and business rules (**ZERO** EF Core or ASP.NET Core MVC dependencies).
- `src/<App>.Application/`: Segregated read query interfaces (`I*Queries`), query/command handlers (CQRS read/write separation), and application service abstractions.
- `src/<App>.Infrastructure/`: EF Core `DbContext` (`IReadDbContext` / `IWriteDbContext`), repositories, migrations, Redis/message broker clients, and `LokiLoggerConfigurationExtensions` (Grafana Loki + Prometheus metrics).
- `tests/<App>.UnitTests/`: Fast, isolated domain/value-object/calculator xUnit tests (injected `TimeProvider`, zero DB/network).
- `tests/<App>.IntegrationTests/`: EF Core/PostgreSQL (Testcontainers), HTTP `WebApplicationFactory<Program>`, authorization/RBAC, and messaging integration tests.
- `tests/<App>.Architecture.Tests/`: Automated Roslyn/reflection boundary & OOP/SOLID/CQRS tests (`ArchitectureTests.cs`).
- `tests/<App>.BDD.Tests/`: **Reqnroll + xUnit (+ optional Playwright)** Gherkin BDD suites (`Features/*.feature`, `Steps/*.cs`).
- `src/<App>.Web/` *(optional)*: Frontend SPA (React + TypeScript + Vite + Vitest + Oxlint).

---

## 2. Non-Negotiable Architectural & Domain Invariants

### 2.1 Enforced Assembly Boundaries (`*.Architecture.Tests`)
Every build runs your Architecture Test suite:
1. **Domain Purity**: Domain assemblies must have **ZERO** references to Entity Framework Core or ASP.NET Core MVC.
2. **Controller Conventions**: Every controller inherits `ControllerBase`, carries `[ApiController]` and `[Route]`, every public action carries an HTTP verb attribute (`[HttpGet]`, `[HttpPost]`, etc.), and every controller constructor injects **interfaces only** (`DIP`).
3. **Zero `DbContext` in Controllers**: Controllers and API services never inject concrete `DbContext`; inject segregated `I*Queries` interfaces and command dispatchers/handlers.
4. **CQRS Read/Write Segregation**: `*Queries.cs` and `*QueryHandler.cs` must inject read-only `I*ReadDbContext` (never `I*WriteDbContext` or call `SaveChanges*`).

### 2.2 OOP, SOLID & Static Analysis Rules (`.editorconfig` + `Directory.Build.props` + Semgrep)
- **Strictly 1 Top-Level C# Type Per File (`SA1402` / `SA1649` / Semgrep `ERROR`)**: Never place multiple classes, records, interfaces, or enums in the same `.cs` file. Put each DTO in its own file under `Models/` or `Contracts/`.
- **Zero Warnings (`TreatWarningsAsErrors=true`)**: All `.NET` builds, Roslyn analyzers, Oxlint (`--deny-warnings`), and Python CI scripts must compile/lint with **0 warnings**.
- **Object-Oriented Programming (OOP) Principles**:
  - **Encapsulation**: Keep domain invariants inside cohesive domain/aggregate types with private/protected setters; avoid anemic data bags.
  - **Abstraction**: Hide persistence and transport behind domain-focused interfaces.
  - **Composition over Inheritance**: Favor injecting collaborating strategies over deep inheritance (`CA1501 <= 4`).
  - **Polymorphism**: Model behavioral variants via polymorphic strategies/interfaces rather than monolithic `switch`/`if-else` chains.
- **Complexity Limits**: Cyclomatic complexity `<= 20` (`CA1502`), class coupling `<= 30` (`CA1506`), inheritance depth `<= 4` (`CA1501`), method length `<= 80` lines.

### 2.3 Observability (Grafana + Loki + Prometheus)
- **Grafana Loki Logging**: Use Serilog + `Serilog.Sinks.Grafana.Loki` (or OpenTelemetry OTLP via Grafana Alloy) with low-cardinality stream labels (`app`, `service_name`, `environment`, `level`) and structured metadata (`SourceContext`, `RequestPath`, `StatusCode`, `TraceId`, `ErrorCategory`). Never put high-cardinality IDs (`UserId`, `OrderId`, `RequestId`) into Loki stream labels.
- **Prometheus Metrics & Health**: Expose `/metrics` and `/health` on every HTTP service.

### 2.4 Real-Time Push & Testing Standards
- **Push Over Poll**: Use SSE, WebSockets, SignalR, or gRPC streaming instead of client polling loops.
- **BDD Framework**: Always use **Reqnroll** (`using Reqnroll;`) + **xUnit**. Never use deprecated `TechTalk.SpecFlow`.
- **Zero Hardcoded Data**: Production code must never contain synthetic mock generators, hardcoded customer/tenant arrays, or test seeders (test seeders belong strictly in `tests/`).

---

## 3. Pre-Coding Checklist for AI Agents
Before generating or editing code:
1. Query `codebase-rag` MCP (`search_hybrid_rag`, `get_canonical_exemplar`, `validate_code_against_guardrails`) to retrieve PRD contracts, ADRs, exemplars, and `#ai-pin` / `#ai-ignore` rules.
2. Validate proposed C#/TS code with `validate_code_against_guardrails` (`SA1402`, layer boundaries, DIP, CQRS, banned imports).
3. Never bypass `.agents/hooks.json` or `deployments/ci-gate.*`.
