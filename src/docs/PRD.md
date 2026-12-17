# Product Requirements Document (`docs/PRD.md`)

> Replace or extend the sections below with your `.NET` project's functional (`F01..`) and non-functional (`N01..`) requirements. `codebase-rag` automatically indexes this file under `category="prd-specification"`.

## 1. Functional Specifications (`F01`+)
- **`F01` — Authentication & Authorization**: Enforce explicit authorization policies and role/permission guards on all state-mutating endpoints.
- **`F02` — Core Domain Workflows**: *(Define your primary domain entities, state transitions, and API/UI flows here.)*

## 2. Non-Functional Specifications & SRE Budgets (`N01`+)
> The SRE Anomaly Detector (`sre-anomaly-detector-agent.md`) and Slow Query Optimizer (`sre-slow-query-agent.md`) evaluate Prometheus, Loki, and PostgreSQL telemetry against these budgets:

- **`N01` — API Latency Budget**: P95 HTTP request latency `< 250 ms` for read endpoints; `< 500 ms` for write commands.
- **`N02` — Availability & Error Budget**: HTTP `5xx` error rate `< 0.2%` (`99.8%+` availability).
- **`N03` — Database Query Budget**: PostgreSQL `pg_stat_statements` mean execution time `< 250 ms`.
- **`N04` — Observability (Grafana + Loki + Prometheus)**: All `.NET` services emit structured JSON/Loki logs (`app`, `service_name`, `environment`, `level`) and Prometheus `/metrics` + `/health`.
- **`N05` — Security & License Hygiene**: Zero blocking SAST findings, zero `HIGH`/`CRITICAL` CVEs, zero strong-copyleft licenses, `>= 90%` test coverage.
