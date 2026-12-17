# Telemetry Anomaly Detector Workflow (Prometheus + Grafana Alerts + Loki)

## 1. Objective
Audits `sre-telemetry-snapshot.json` strictly across `[lastExecutionTimeUtc -> NOW]` for latency, error-rate, saturation, or container restart anomalies.

## 2. Steps
1. Check Prometheus `targets_up`, `api_p95_latency_ms` (> 500ms / route SLA), `http_5xx_rate` (> 0.5%), and `container_restarts`.
2. Check firing `grafanaAlerts` returned by Grafana Alertmanager API.
3. Suppress entries matched by `#ai-ignore` in `codebase-rag` or active 6-hour cooldowns.
4. Return structured triage routing to `log-error-autofix.md` and `slow-sql-optimizer.md`.
