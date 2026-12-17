# Autonomous SRE Orchestrator Workflow (Grafana + Loki + Prometheus + PostgreSQL)

## 1. Objective
Oversees live service reliability across **Grafana Alerts**, **Grafana Loki** log streams, **Prometheus** Golden Signals, and **PostgreSQL `pg_stat_statements`** strictly across `[lastExecutionTimeUtc -> NOW]`.

## 2. Orchestration Sequence
1. Fetch snapshot WITHOUT advancing checkpoint:
   `python3 ai-automations/orchestration/fetch_telemetry.py`
2. Run **Telemetry Anomaly Detector** (`telemetry-anomaly-detector.md`).
3. Dispatch **Error Log Autofix** (`log-error-autofix.md`) on un-suppressed Loki error streams.
4. Dispatch **Slow SQL Optimizer** (`slow-sql-optimizer.md`) on queries breaching `250ms`.
5. Route actionable fixes onto an isolated `sre/<slug>` branch through `dev-triad`.
6. Advance checkpoint (`--advance-checkpoint --cooldown-signature ...`) ONLY after clean completion.
