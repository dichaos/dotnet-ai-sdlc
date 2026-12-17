# System Architecture Blueprint (.NET + Grafana + Loki + Prometheus)

## 1. Executive Architecture Summary

This `.NET` platform separates domain invariants, CQRS read/write execution, infrastructure persistence, and real-time observability into clean architectural boundaries:

1. **Modular Layer Isolation**: Domain models (`*.Domain`) remain free of persistence/transport coupling. Thin HTTP/API layers (`*.Api`) delegate via segregated interfaces.
2. **Polyglot / Relational Persistence**: PostgreSQL (with optional TimescaleDB for time-series and Redis for hot cache) governed by EF Core read/write contexts (`IReadDbContext` / `IWriteDbContext`).
3. **Full-Stack Open-Source Observability**:
   - **Prometheus**: Scrapes `/metrics` from `.NET` APIs/workers, PostgreSQL (`postgres-exporter`), and containers (`cadvisor` / `node-exporter`).
   - **Grafana Loki**: Collects structured JSON logs via `Serilog.Sinks.Grafana.Loki` (or OTLP -> Grafana Alloy -> Loki) with low-cardinality stream labels (`app`, `service_name`, `environment`, `level`) and structured metadata (`TraceId`, `ErrorCategory`, `RequestPath`).
   - **Grafana**: Pre-provisioned dashboards + unified alerting backed by Prometheus and Loki.

---

## 2. High-Level System Flow

```mermaid
flowchart TD
    Client["Web / Mobile / Partner Clients"] -->|HTTPS REST / SSE / WebSockets| Api["ASP.NET Core API (/health, /metrics, /swagger)"]
    Api --> App["Application Layer (CQRS Queries & Commands)"]
    App --> Domain["Domain Layer (Aggregates, Value Objects, Rules)"]
    App --> DB[("PostgreSQL (+ pg_stat_statements)")]
    App --> Cache[("Redis Cache")]

    Api -.->|"/metrics"| Prom["Prometheus (:9090)"]
    DB -.->|"postgres-exporter (:9187)"| Prom
    Api -.->|"Serilog / OTLP Structured Logs"| Loki["Grafana Loki (:3100)"]
    Prom --> Grafana["Grafana (:3000)"]
    Loki --> Grafana
    Prom --> SreAgent["Autonomous SRE Healer (fetch_telemetry.py)"]
    Loki --> SreAgent
    DB --> SreAgent
```
