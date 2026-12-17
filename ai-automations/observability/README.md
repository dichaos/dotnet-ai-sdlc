# Always-On Local Observability Stack (Grafana + Loki + Prometheus + Alloy + Postgres Exporter)

Runs 100% locally for £0.00 cloud cost using official open-source Grafana Labs & Prometheus images:

```bash
docker compose -f ai-automations/observability/docker-compose.observability.yml up -d
```

## Endpoints
- **Grafana**: `http://localhost:3000` (`admin` / `local-dev-admin`) — pre-provisioned with **Prometheus**, **Loki**, **Alerting Rules**, and 4 dashboards (`API Performance`, `Database Performance`, `Docker Containers`, `Error Logs (Loki)`).
- **Grafana Loki**: `http://localhost:3100` — structured log ingestion (`Serilog.Sinks.Grafana.Loki` or OTLP via Grafana Alloy).
- **Prometheus**: `http://localhost:9090` — metrics scraper (`/metrics` from `.NET` API + `postgres-exporter` + OTLP remote write from Alloy).
- **Grafana Alloy (OTLP Collector)**: `localhost:4317` (gRPC), `localhost:4318` (HTTP), `http://localhost:12345` (UI).
- **Postgres Exporter**: `http://localhost:9187` (set `PG_EXPORTER_DSN` in `.env` or environment).

## Wiring Your .NET Service
Option A (**Direct Serilog -> Loki**, pre-included in `LokiLoggerConfigurationExtensions.cs`):
- Add `Serilog.Sinks.Grafana.Loki` and set `Logging__LokiUrl=http://localhost:3100` (or `http://loki:3100` in Compose).
- Stream labels: `app`, `service_name`, `environment`, `level`. Structured metadata: `TraceId`, `SourceContext`, `RequestPath`, `StatusCode`, `ErrorCategory`.

Option B (**OpenTelemetry OTLP -> Grafana Alloy -> Prometheus + Loki**):
- Add `OpenTelemetry.Exporter.OpenTelemetryProtocol` and point `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317`.
