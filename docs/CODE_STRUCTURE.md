# Code Structure & Engineering Standards (.NET)

This document defines the physical layout, `.NET` solution topology, architectural boundary invariants, CQRS/OOP/SOLID conventions, and observability integration.

- **System Architecture**: [docs/SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md)
- **Database & DDD Design**: [docs/DATABASE_DESIGN_DDD.md](DATABASE_DESIGN_DDD.md)
- **AI Coding Contract**: [docs/AI_ARCHITECTURE.md](AI_ARCHITECTURE.md)

---

## 1. Repository Layout

```text
<ProjectRoot>/
├── .editorconfig                         # Solution-wide Roslyn analyzer & SA1402 formatting rules
├── .semgrepignore                        # SAST exclusion paths
├── Directory.Build.props                 # TreatWarningsAsErrors=true + analyzer enforcement
├── GEMINI.md / AGENTS.md                 # AI-SDLC workspace contracts
├── .agents/                              # Custom Agents, Skills, Always-On Rule & PreToolUse AST Hook
├── ai-automations/                       # Hybrid RAG MCP, AST hooks, Triad/DevSecOps/SRE orchestration, Grafana/Loki compose
├── deployments/                          # Master CI Gate (ci-gate.sh/.ps1), Static Analysis, Security Checks, Deploy & HTML Reports
├── docs/                                 # PRD, Architecture Blueprints, ADRs, Living Memory decisions
├── infrastructure/                       # Monitoring (Prometheus, alert_rules, Grafana provisioning & dashboards), DB init
├── src/                                  # .NET Solution & Projects (+ optional Frontend SPA)
│   ├── <App>.Domain/                     # Entities, Aggregates, Value Objects, Domain Services (Zero EF/MVC)
│   ├── <App>.Application/                # CQRS Read Queries / Write Commands, DTOs, Interfaces
│   ├── <App>.Infrastructure/             # EF Core DbContexts, Migrations, Loki/Prometheus Observability, Brokers/Cache
│   ├── <App>.Api/                        # Thin ASP.NET Core Controllers, Models/DTOs, /health, /metrics, OpenAPI
│   └── <App>.Web/                        # Optional Frontend SPA (React + TypeScript + Vite + Vitest + Oxlint)
└── tests/
    ├── <App>.UnitTests/                  # Fast isolated domain/application xUnit tests
    ├── <App>.IntegrationTests/           # EF Core / Postgres / HTTP WebApplicationFactory tests
    ├── <App>.Architecture.Tests/         # Reflection/NetArchTest boundary & SOLID checks
    └── <App>.BDD.Tests/                  # Reqnroll + xUnit (+ optional Playwright) Gherkin specs
```

---

## 2. Static Quality & SOLID Rules (`.editorconfig` + `csharp-solid-rules.yml`)

| Rule / Tool | Enforcement | Policy |
| :--- | :--- | :--- |
| `SA1402` & `SA1649` + Semgrep `csharp-single-class-per-file` | **Build / AST / SAST Error** | Strictly **1 top-level C# type per file**, file name matching type name |
| `CA1502` | Roslyn Rule | Maximum cyclomatic complexity of **20** per method |
| `CA1506` | Roslyn Rule | Maximum class coupling of **30** dependencies |
| `CA1501` | Roslyn Rule | Maximum inheritance hierarchy depth of **4** |
| `csharp-cqrs-no-dbcontext-in-controllers` | AST Hook + Semgrep Error | Controllers inject segregated `I*Queries` & command interfaces, never concrete `DbContext` |
| `csharp-cqrs-no-write-in-query-handlers` | AST Hook + Semgrep Error | Query classes/handlers are strictly read-only (zero `SaveChanges*` or write contexts) |
| `csharp-solid-no-direct-db-instantiation` | AST Hook + Semgrep Error | Prohibit ad-hoc `new NpgsqlConnection` / `new SqlConnection` bypassing DI/EF Core |
| `Oxlint` (`.oxlintrc.json`) | CI Failure (`--deny-warnings`) | TypeScript, JSX, React hooks (`0` warnings / `0` errors) |
