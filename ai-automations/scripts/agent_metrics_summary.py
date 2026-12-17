#!/usr/bin/env python3
"""Summarizes local AI-SDLC Agent Eval & Token Efficiency Telemetry (`.agents/.metrics/*.jsonl`)."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def summarize_metrics(repo_root: Path) -> Dict[str, Any]:
    metrics_dir = repo_root / ".agents" / ".metrics"
    runs = _read_jsonl(metrics_dir / "triad-runs.jsonl")
    denials = _read_jsonl(metrics_dir / "ast-hook-denials.jsonl")

    total_runs = len(runs)
    green_runs = sum(1 for r in runs if r.get("all_green"))
    avg_diag_chars = round(sum(int(r.get("diagnostic_chars", 0)) for r in runs) / total_runs, 1) if total_runs else 0.0

    rule_counts: Counter[str] = Counter()
    for d in denials:
        for rule in d.get("rules") or []:
            rule_counts[str(rule)] += 1

    return {
        "total_evaluator_runs": total_runs,
        "green_runs": green_runs,
        "green_rate_pct": round((green_runs / total_runs) * 100.0, 1) if total_runs else 0.0,
        "avg_diagnostic_chars": avg_diag_chars,
        "avg_diagnostic_est_tokens": round(avg_diag_chars / 4.0, 1),
        "total_ast_hook_denials": len(denials),
        "top_ast_denial_rules": rule_counts.most_common(10),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize local AI-SDLC agent eval & token telemetry.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(json.dumps(summarize_metrics(args.repo_root), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
