#!/usr/bin/env python3
"""Generates non-secret deployment topology metadata (`production-config.json`).

Reads `deployments/deploy/deploy.config.json` (and optional `.env` keys without
exposing raw secret values) so SRE & DAST automation scripts discover active
Grafana, Loki, Prometheus, and health URLs dynamically.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict


def build_production_config(deploy_config_path: Path) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {}
    if deploy_config_path.is_file():
        cfg = json.loads(deploy_config_path.read_text(encoding="utf-8"))

    host = str(cfg.get("target_host", "localhost")) or "localhost"
    api_port = int(cfg.get("api_port", 5000))
    web_port = int(cfg.get("web_port", 8080))
    health_path = str(cfg.get("health_path", "/health"))

    return {
        "projectName": cfg.get("project_name", "DotNetApp"),
        "deployTarget": cfg.get("deploy_target", "local"),
        "targetHost": host,
        "sshPort": int(cfg.get("ssh_port", 22)),
        "remotePath": cfg.get("remote_path", ""),
        "endpoints": {
            "healthUrl": cfg.get("health_url") or f"http://{host}:{api_port}{health_path}",
            "webUrl": f"http://{host}:{web_port}",
            "prometheusUrl": cfg.get("prometheus_url", f"http://{host}:9090"),
            "lokiUrl": cfg.get("loki_url", f"http://{host}:3100"),
            "grafanaUrl": cfg.get("grafana_url", f"http://{host}:3000"),
        },
        "database": {
            "container": cfg.get("pg_container", "postgres"),
            "user": cfg.get("pg_user", "postgres"),
            "database": cfg.get("pg_db", "appdb"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate non-secret production-config.json")
    parser.add_argument("--deploy-config", type=Path, default=Path("deployments/deploy/deploy.config.json"))
    parser.add_argument("--output", type=Path, default=Path("deployments/deploy/production-config.json"))
    args = parser.parse_args()

    payload = build_production_config(args.deploy_config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
