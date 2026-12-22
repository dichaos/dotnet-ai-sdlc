#!/usr/bin/env python3
"""Cross-Platform Gapless SRE Telemetry Collector for .NET + Grafana + Loki + Prometheus.

Queries Prometheus, Grafana Loki, Grafana Alerts, and PostgreSQL (`pg_stat_statements`)
strictly for the window `[lastExecutionTimeUtc -> NOW]` tracked in `sre-agent-state.json`.

Design Guarantees:
1. Cross-platform (macOS, Linux, Windows) using Python stdlib only.
2. Config-driven via `ai-automations/rules/devsecops.config.json` and `deployments/deploy/deploy.config.json`.
3. Crash-safe checkpointing: fetching telemetry NEVER advances the checkpoint.
   Call `--advance-checkpoint` ONLY after SRE remediation completes cleanly.
4. Circuit-breaker cooldowns: suppresses re-ticketing of already-investigated anomaly signatures for 6 hours.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ORCH_DIR = Path(__file__).resolve().parent
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import sanitize_untrusted_text  # noqa: E402


DEFAULT_STATE_PATH = Path("ai-automations/state/sre-agent-state.json")
DEFAULT_SNAPSHOT_PATH = Path("ai-automations/state/sre-telemetry-snapshot.json")
DEFAULT_CONFIG_PATH = Path("ai-automations/rules/devsecops.config.json")


def parse_iso_utc(raw: str) -> datetime:
    cleaned = raw.replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_json_dict(path: Path) -> Dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def load_state(state_path: Path) -> Dict[str, Any]:
    data = load_json_dict(state_path)
    if data:
        return data
    return {
        "version": "2.0.0",
        "lastExecutionTimeUtc": None,
        "runsCount": 0,
        "environment": "local",
        "cooldowns": {},
    }


def resolve_window(state: Dict[str, Any], default_lookback_minutes: int = 30) -> tuple[datetime, datetime, bool]:
    now = datetime.now(timezone.utc)
    last_raw = state.get("lastExecutionTimeUtc")
    if last_raw:
        try:
            start = parse_iso_utc(last_raw)
            if start < now:
                return start, now, True
        except ValueError:
            pass
    return now - timedelta(minutes=default_lookback_minutes), now, False


def http_get_json(url: str, timeout: int = 6, bearer_token: str = "") -> Any:
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"Unsupported URL scheme: {url}")
    headers = {"Accept": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        return json.loads(resp.read().decode("utf-8"))


def query_prometheus(prometheus_url: str, lookback_seconds: int) -> tuple[Dict[str, Any], List[str]]:
    window = f"{max(lookback_seconds, 60)}s"
    queries = {
        "targets_up": "up",
        "api_p95_latency_ms": (
            f"histogram_quantile(0.95, sum(rate(http_server_request_duration_seconds_bucket[{window}])) by (le, http_route)) * 1000"
        ),
        "legacy_api_p95_latency_ms": (
            f"histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[{window}])) by (le, route)) * 1000"
        ),
        "http_5xx_rate": (
            f"sum(rate(http_server_request_duration_seconds_count{{http_response_status_code=~'5..'}}[{window}])) by (service_name, http_route)"
        ),
        "process_restarts": (
            f"changes(process_start_time_seconds[{window}])"
        ),
        "active_db_connections": "pg_stat_activity_count",
    }
    metrics: Dict[str, Any] = {}
    errors: List[str] = []
    for name, expr in queries.items():
        encoded = urllib.parse.urlencode({"query": expr})
        url = f"{prometheus_url.rstrip('/')}/api/v1/query?{encoded}"
        try:
            data = http_get_json(url)
            if isinstance(data, dict) and data.get("status") == "success":
                metrics[name] = data.get("data", {}).get("result", [])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            errors.append(f"Prometheus query '{name}' failed: {exc}")
    return metrics, errors


def query_loki(loki_url: str, start: datetime, end: datetime, limit: int = 200) -> tuple[List[Dict[str, Any]], List[str]]:
    start_ns = int(start.timestamp() * 1_000_000_000)
    end_ns = int(end.timestamp() * 1_000_000_000)
    queries = [
        '{app=~".+", level=~"error|critical|Error|Fatal"}',
        '{service_name=~".+", severity_text=~"ERROR|FATAL|CRITICAL|Error|Critical"}',
    ]
    combined: List[Dict[str, Any]] = []
    errors: List[str] = []
    seen_labels = set()

    for logql in queries:
        params = urllib.parse.urlencode(
            {
                "query": logql,
                "start": str(start_ns),
                "end": str(end_ns),
                "limit": str(limit),
            }
        )
        url = f"{loki_url.rstrip('/')}/loki/api/v1/query_range?{params}"
        try:
            data = http_get_json(url)
            if isinstance(data, dict) and data.get("status") == "success":
                for stream in data.get("data", {}).get("result", []):
                    key = json.dumps(stream.get("stream", {}), sort_keys=True)
                    if key not in seen_labels:
                        seen_labels.add(key)
                        combined.append(stream)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            errors.append(f"Loki query ({logql}) failed: {exc}")

    # Only report errors if all LogQL queries failed and returned nothing
    return combined, ([] if combined or not errors else errors[:1])


def query_grafana_alerts(grafana_url: str) -> tuple[List[Dict[str, Any]], List[str]]:
    """Checks Grafana firing/active alert instances (supports optional GRAFANA_API_TOKEN)."""
    if not grafana_url:
        return [], []
    url = f"{grafana_url.rstrip('/')}/api/alertmanager/grafana/api/v2/alerts?active=true"
    token = os.environ.get("GRAFANA_API_TOKEN", "").strip()
    try:
        data = http_get_json(url, timeout=5, bearer_token=token)
        if isinstance(data, list):
            return data, []
        return [], []
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return [], [f"Grafana alerts query failed: {exc}"]


def query_pg_slow_statements(
    pg_container: str,
    pg_user: str,
    pg_db: str,
    threshold_ms: float = 250.0,
) -> tuple[List[Dict[str, Any]], List[str]]:
    """Queries Docker PostgreSQL/TimescaleDB pg_stat_statements for slow SQL queries."""
    sql = (
        "SELECT json_agg(t) FROM ("
        "SELECT query, calls, round(mean_exec_time::numeric, 2) AS mean_ms, rows "
        "FROM pg_stat_statements "
        f"WHERE mean_exec_time >= {threshold_ms} "
        "ORDER BY mean_exec_time DESC LIMIT 10"
        ") t;"
    )
    cmd = ["docker", "exec", pg_container, "psql", "-U", pg_user, "-d", pg_db, "-t", "-A", "-c", sql]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        if res.returncode != 0:
            return [], [f"pg_stat_statements query failed: {res.stderr.strip()}"]
        raw = res.stdout.strip()
        if not raw or raw == "null":
            return [], []
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else [], []
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        return [], [f"pg_stat_statements unavailable: {exc}"]


def is_in_cooldown(state: Dict[str, Any], signature: str, now: datetime) -> bool:
    until_raw = state.get("cooldowns", {}).get(signature)
    if not until_raw:
        return False
    try:
        return now < parse_iso_utc(until_raw)
    except ValueError:
        return False


def advance_checkpoint(
    state_path: Path,
    window_end_utc: str,
    window_start_utc: str,
    cooldown_signatures: Optional[List[str]] = None,
    cooldown_hours: int = 6,
) -> Dict[str, Any]:
    """Commits the new gapless checkpoint ONLY after the SRE agent finishes processing."""
    state = load_state(state_path)
    now = parse_iso_utc(window_end_utc)
    state["lastExecutionTimeUtc"] = window_end_utc
    state["runsCount"] = int(state.get("runsCount", 0)) + 1
    state["lastExecutionWindow"] = {
        "startUtc": window_start_utc,
        "endUtc": window_end_utc,
    }
    cooldowns = state.setdefault("cooldowns", {})
    active_cooldowns = {
        sig: exp for sig, exp in cooldowns.items() if not exp or now < parse_iso_utc(exp)
    }
    for sig in cooldown_signatures or []:
        active_cooldowns[sig] = (now + timedelta(hours=cooldown_hours)).isoformat().replace("+00:00", "Z")
    state["cooldowns"] = active_cooldowns

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def sanitize_loki_streams(streams: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[str]]:
    """Sanitizes untrusted Loki log lines and flags any embedded indirect prompt-injection attempts."""
    sanitized_streams: List[Dict[str, Any]] = []
    injection_warnings: List[str] = []
    for stream in streams:
        values = stream.get("values") or []
        clean_values: List[List[str]] = []
        for pair in values:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                ts, line = str(pair[0]), str(pair[1])
                res = sanitize_untrusted_text(line, label="UNTRUSTED_LOKI_LOG", max_chars=1200)
                if res["injection_detected"]:
                    injection_warnings.append(
                        f"Loki prompt-injection markers neutralized ({','.join(res['injection_flags'])})"
                    )
                clean_values.append([ts, res["framed"]])
        sanitized_streams.append({"stream": stream.get("stream", {}), "values": clean_values})
    return sanitized_streams, injection_warnings


def sanitize_grafana_alerts(alerts: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[str]]:
    """Sanitizes untrusted alert annotations/summaries from Grafana Alertmanager."""
    clean_alerts: List[Dict[str, Any]] = []
    injection_warnings: List[str] = []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        copy_alert = dict(alert)
        ann = copy_alert.get("annotations")
        if isinstance(ann, dict):
            clean_ann: Dict[str, Any] = {}
            for k, v in ann.items():
                res = sanitize_untrusted_text(str(v), label="UNTRUSTED_ALERT_TEXT", max_chars=800)
                if res["injection_detected"]:
                    injection_warnings.append(
                        f"Grafana alert annotation '{k}' prompt-injection neutralized ({','.join(res['injection_flags'])})"
                    )
                clean_ann[k] = res["framed"]
            copy_alert["annotations"] = clean_ann
        clean_alerts.append(copy_alert)
    return clean_alerts, injection_warnings


def fetch_snapshot(
    state_path: Path,
    snapshot_path: Path,
    prometheus_url: str = "http://localhost:9090",
    loki_url: str = "http://localhost:3100",
    grafana_url: str = "http://localhost:3000",
    pg_container: str = "postgres",
    pg_user: str = "postgres",
    pg_db: str = "appdb",
    db_engine: str = "postgres",
    slow_query_ms: float = 250.0,
    lookback_minutes: int = 30,
    environment: str = "local",
) -> Dict[str, Any]:
    state = load_state(state_path)
    start, end, is_continuous = resolve_window(state, default_lookback_minutes=lookback_minutes)
    duration_sec = max(int((end - start).total_seconds()), 1)

    metrics, prom_errors = query_prometheus(prometheus_url, duration_sec)
    raw_loki_streams, loki_errors = query_loki(loki_url, start, end)
    raw_grafana_alerts, grafana_errors = query_grafana_alerts(grafana_url)
    loki_streams, loki_inj = sanitize_loki_streams(raw_loki_streams)
    grafana_alerts, graf_inj = sanitize_grafana_alerts(raw_grafana_alerts)
    injection_warnings = loki_inj + graf_inj
    if db_engine == "postgres" and pg_container:
        slow_queries, pg_errors = query_pg_slow_statements(pg_container, pg_user, pg_db, slow_query_ms)
    else:
        slow_queries, pg_errors = [], []

    snapshot = {
        "environment": environment,
        "windowStartUtc": start.isoformat().replace("+00:00", "Z"),
        "windowEndUtc": end.isoformat().replace("+00:00", "Z"),
        "windowDurationSeconds": duration_sec,
        "isContinuousFromLastRun": is_continuous,
        "activeCooldowns": [
            sig for sig in state.get("cooldowns", {}) if is_in_cooldown(state, sig, end)
        ],
        "metrics": metrics,
        "lokiErrorStreams": loki_streams,
        "grafanaAlerts": grafana_alerts,
        "slowQueries": slow_queries,
        "injectionWarnings": injection_warnings,
        "collectorErrors": prom_errors + loki_errors + grafana_errors + pg_errors,
    }

    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description="Gapless SRE Telemetry Collector (Prometheus + Grafana + Loki + PG)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--environment", default="local")
    parser.add_argument("--prometheus-url", default=None)
    parser.add_argument("--loki-url", default=None)
    parser.add_argument("--grafana-url", default=None)
    parser.add_argument("--pg-container", default=None)
    parser.add_argument("--pg-user", default=None)
    parser.add_argument("--pg-db", default=None)
    parser.add_argument("--slow-query-ms", type=float, default=250.0)
    parser.add_argument("--lookback-minutes", type=int, default=30)
    parser.add_argument(
        "--advance-checkpoint",
        action="store_true",
        help="Advance sre-agent-state.json using the window in --output snapshot (run AFTER triage succeeds).",
    )
    parser.add_argument(
        "--cooldown-signature",
        action="append",
        default=[],
        help="Anomaly signature to place in 6-hour cooldown so it is not re-ticketed immediately.",
    )
    args = parser.parse_args()

    if args.advance_checkpoint:
        if not args.output.is_file():
            print(json.dumps({"error": f"Snapshot file not found: {args.output}"}), file=sys.stderr)
            return 1
        snap = json.loads(args.output.read_text(encoding="utf-8"))
        updated = advance_checkpoint(
            state_path=args.state_file,
            window_start_utc=snap["windowStartUtc"],
            window_end_utc=snap["windowEndUtc"],
            cooldown_signatures=args.cooldown_signature,
        )
        print(json.dumps({"status": "checkpoint_advanced", "state": updated}, indent=2))
        return 0

    cfg = load_json_dict(args.config)
    prom_url = args.prometheus_url or str(cfg.get("prometheus_url", "http://localhost:9090"))
    loki_url = args.loki_url or str(cfg.get("loki_url", "http://localhost:3100"))
    grafana_url = args.grafana_url or str(cfg.get("grafana_url", "http://localhost:3000"))
    pg_container = args.pg_container if args.pg_container is not None else str(cfg.get("pg_container", "postgres"))
    pg_user = args.pg_user or str(cfg.get("pg_user", "postgres"))
    pg_db = args.pg_db or str(cfg.get("pg_db", "appdb"))
    db_engine = str(cfg.get("db_engine", "postgres"))

    snapshot = fetch_snapshot(
        state_path=args.state_file,
        snapshot_path=args.output,
        prometheus_url=prom_url,
        loki_url=loki_url,
        grafana_url=grafana_url,
        pg_container=pg_container,
        pg_user=pg_user,
        pg_db=pg_db,
        db_engine=db_engine,
        slow_query_ms=args.slow_query_ms,
        lookback_minutes=args.lookback_minutes,
        environment=args.environment,
    )
    print(json.dumps(snapshot, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
