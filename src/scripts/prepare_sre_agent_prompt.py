#!/usr/bin/env python3
"""Prepares the Stage 0b Pre-Deploy SRE & Observability prompt (Grafana + Loki + Prometheus)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare pre-deploy SRE observability prompt.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--base-ref", default="")
    parser.add_argument("--target", default="local")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    cfg_path = args.repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    snap_path = args.repo_root / "ai-automations" / "state" / "sre-telemetry-snapshot.json"
    snap = snap_path.read_text(encoding="utf-8")[:2500] if snap_path.is_file() else "{}"
    wf = args.repo_root / "ai-automations" / "workflows" / "pre-deploy-sre-agent.md"
    wf_text = wf.read_text(encoding="utf-8") if wf.is_file() else ""

    prompt = (
        f"# Pre-Deploy SRE & Grafana/Loki Observability Audit (Target: {args.target})\n\n"
        f"## Observability Config\n```json\n{json.dumps(cfg, indent=2)}\n```\n\n"
        f"## Latest Telemetry Snapshot\n```json\n{snap}\n```\n\n"
        f"## Instructions\n{wf_text}\n"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(prompt, encoding="utf-8")
    print(f"[SRE-AGENT] Prompt written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
