# Containerized Platform & Observability Topology

All application and observability containers run over Docker Compose with explicit healthchecks, non-root `.NET` application images, and persistent volumes for PostgreSQL, Prometheus, and Grafana Loki.

## Core & Observability Services

| Service | Container | Default Port(s) | Purpose |
| :--- | :--- | :--- | :--- |
| **API Host** | `api` | `5000` (`8080` internal) | ASP.NET Core Web API (`/health`, `/metrics`, `/swagger/v1/swagger.json`) |
| **Web Frontend** *(optional)* | `web` | `5173` (`80` internal) | React / Vite SPA served via unprivileged nginx |
| **PostgreSQL** | `postgres` | `5432` | Relational store with `pg_stat_statements` enabled |
| **Grafana** | `grafana` | `3000` | Pre-provisioned dashboards & unified alerting (`Prometheus` + `Loki`) |
| **Grafana Loki** | `loki` | `3100` | Structured log aggregation (`{app=~".+", level=~"error|critical"}`) |
| **Prometheus** | `prometheus` | `9090` | Metrics scraper & alert rule evaluation |
| **Grafana Alloy** | `alloy` | `4317`, `4318`, `12345` | OpenTelemetry OTLP receiver routing traces/metrics/logs to Prometheus & Loki |
| **Postgres Exporter** | `postgres-exporter` | `9187` | PostgreSQL connection & query metrics for Prometheus |
