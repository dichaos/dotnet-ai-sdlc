# PostgreSQL Slow SQL Optimizer Workflow

## 1. Objective
Eliminates PostgreSQL / TimescaleDB slow queries exceeding `250ms` mean execution time in `pg_stat_statements`.

## 2. Steps
1. Filter `VACUUM`, `ANALYZE`, and documented `#ai-ignore` queries (`RAG-SQL-001`).
2. Inspect EF Core query projections (missing `.AsNoTracking()`, N+1 loops, missing indexes).
3. Author non-transactional EF Core migrations (`CREATE INDEX CONCURRENTLY`, `suppressTransaction: true`) or EF query refactors via `dev-triad` on `sre/<slug>`.
