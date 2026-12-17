# PostgreSQL Slow Query & Non-Blocking Index Rule (`RAG-SQL-001`)

- **Action**: `ignore-maintenance`
- **Budget**: `250ms` mean execution time

## Rules
1. Ignore background `VACUUM`, `ANALYZE`, `pg_stat_*`, and TimescaleDB background worker statements.
2. Any application query exceeding `250ms` MUST be optimized via EF Core query tuning (`.AsNoTracking()`, projections, compiled queries) or a non-transactional `CREATE INDEX CONCURRENTLY` migration (`suppressTransaction: true`).
