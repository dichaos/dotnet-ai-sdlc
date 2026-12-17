# Stage 0b: Pre-Deploy SRE & Grafana/Loki Observability Verification

## 1. Objective
Confirms Grafana, Loki, Prometheus, Grafana Alloy, and alert provisioning assets remain valid before deployment.

## 2. Steps
1. Check `ai-automations/observability/prometheus.yml` matches the `.NET` API metrics target configured in `devsecops.config.json`.
2. Confirm `loki-config.yaml`, `config.alloy`, and `grafana/provisioning/` datasources/dashboards validate cleanly.
3. Inspect `sre-telemetry-snapshot.json` (if running) for active firing alerts or degraded `up` targets.
