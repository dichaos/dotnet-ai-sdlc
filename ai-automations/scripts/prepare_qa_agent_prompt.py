#!/usr/bin/env python3
"""Prepares the Stage 0c Pre-Deploy QA Engineer Test Pyramid prompt."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare pre-deploy QA Test Pyramid prompt.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--base-ref", default="")
    parser.add_argument("--target", default="local")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    cfg_path = args.repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    stat = subprocess.run(["git", "diff", "--stat", "HEAD~1..HEAD"], cwd=args.repo_root, capture_output=True, text=True)
    wf = args.repo_root / "ai-automations" / "workflows" / "pre-deploy-qa-engineer.md"
    wf_text = wf.read_text(encoding="utf-8") if wf.is_file() else ""

    prompt = (
        f"# Pre-Deploy QA Engineer Verification (Target: {args.target})\n\n"
        f"## Solution Config\n```json\n{json.dumps(cfg, indent=2)}\n```\n\n"
        f"## Recent Changes\n```\n{stat.stdout.strip() or 'No diff available'}\n```\n\n"
        f"## Instructions\n{wf_text}\n"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(prompt, encoding="utf-8")
    print(f"[QA-AGENT] Prompt written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
