#!/usr/bin/env python3
"""Prepares the Stage 0a Pre-Deploy Documentation Sync prompt from git diff."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def collect_git_changes(repo_root: Path, base_ref: str = "") -> tuple[str, str]:
    diff_range = f"{base_ref}..HEAD" if base_ref else "HEAD~1..HEAD"
    stat = subprocess.run(["git", "diff", "--stat", diff_range], cwd=repo_root, capture_output=True, text=True)
    if stat.returncode != 0:
        stat = subprocess.run(["git", "status", "--short"], cwd=repo_root, capture_output=True, text=True)
    log = subprocess.run(["git", "log", "-n", "10", "--oneline"], cwd=repo_root, capture_output=True, text=True)
    return stat.stdout.strip(), log.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare pre-deploy docs sync prompt.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--base-ref", default="")
    parser.add_argument("--target", default="local")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    stat_out, log_out = collect_git_changes(args.repo_root, args.base_ref)
    workflow = args.repo_root / "ai-automations" / "workflows" / "pre-deploy-docs-sync.md"
    wf_text = workflow.read_text(encoding="utf-8") if workflow.is_file() else ""

    prompt = (
        f"# Pre-Deploy Documentation Sync Task (Target: {args.target})\n\n"
        f"## Recent Commits\n```\n{log_out or 'No commits found'}\n```\n\n"
        f"## Changed Files Summary\n```\n{stat_out or 'Clean working tree'}\n```\n\n"
        f"## Instructions\n{wf_text}\n"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(prompt, encoding="utf-8")
    print(f"[DOCS-SYNC] Prompt written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
