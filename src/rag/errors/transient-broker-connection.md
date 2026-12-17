# Transient Startup Dependency Connection Error (`RAG-ERR-002`)

- **Action**: `ignore`
- **Signature**: `Connection refused` or `Transient failure` during initial container boot (< 30s)

## Rationale
During cold `docker compose up`, `.NET` workers and APIs may log 1–2 transient connection retries before PostgreSQL, Redis, or message brokers pass healthchecks. Ignore single-occurrence startup logs unless they persist beyond 60 seconds.
