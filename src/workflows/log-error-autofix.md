# Grafana Loki Error Log Autofix Workflow

## 1. Objective
Inspects Grafana Loki streams (`{app=~".+", level=~"error|critical|Error|Fatal"}`) from the gapless `sre-telemetry-snapshot.json` window.

## 2. Steps
1. Cross-reference exception signatures against `codebase-rag` (`ai-automations/rag/errors/`) to ignore documented `#ai-ignore` entries.
2. Skip anomaly signatures currently inside a 6-hour cooldown window.
3. For novel `.NET` / SPA exceptions, synthesize a minimal reproduction ticket and send it through `dev-triad` on `sre/<slug>`.
4. Verify telemetry structured logging preserves Grafana Loki labels (`app`, `service_name`, `environment`, `level`).
