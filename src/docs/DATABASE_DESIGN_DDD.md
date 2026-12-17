# Database Design & Domain-Driven Design (DDD) Architecture

## 1. Strategic & Tactical DDD Principles
- **Aggregate Roots**: Transactional consistency boundaries. Mutating operations pass through intent-revealing methods on the aggregate root rather than public property setters.
- **Value Objects**: Immutable types validating invariants at construction.
- **CQRS Read/Write Separation**:
  - **Write Path**: `IWriteDbContext` / EF Core aggregates enforcing ACID invariants and raising domain/outbox events.
  - **Read Path**: `IReadDbContext` (`AsNoTracking()`) projecting flat DTOs cleanly without entity tracking overhead.

## 2. PostgreSQL & Migration Hygiene
1. **Enable `pg_stat_statements`**: Required for the SRE Slow Query Optimizer (`sre-slow-query-agent.md`) to surface queries exceeding the latency budget (default `250 ms`).
2. **Non-Locking Index Creation**: Index optimizations on production tables MUST use `CREATE INDEX CONCURRENTLY IF NOT EXISTS ...` executed **non-transactionally** (in EF Core migrations: `migrationBuilder.Sql("CREATE INDEX CONCURRENTLY IF NOT EXISTS ...", suppressTransaction: true)`), followed by verification of `pg_index.indisvalid = true`.
3. **Seeder Isolation**: Test seed data belongs strictly inside `tests/` fixtures, never inside production assemblies.
