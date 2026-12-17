# Dependency Pinning & Upgrade Guardrails (`#ai-pin`)

- **Action**: `enforce`
- **Scope**: `*.csproj`, `package.json`, `Dockerfile*`, `global.json`

## Rules
1. Never auto-upgrade major `.NET` / EF Core / ASP.NET Core / React versions during automated patch sweeps without an approved ADR (`docs/adr/`).
2. Always match `Microsoft.EntityFrameworkCore.*` minor/major versions with `Npgsql.EntityFrameworkCore.PostgreSQL`.
3. Never use `TechTalk.SpecFlow` (`#ai-ignore` legacy dependency); always use **Reqnroll**.
4. Prefer `.NET` LTS releases (`net8.0`, `net10.0`, etc.) verified against `endoflife.date`.
