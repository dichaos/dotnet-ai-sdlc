#!/usr/bin/env python3
"""Stryker.NET Mutation Testing Runner & JSON Normalizer (`stryker-report.json`).

Executes `dotnet stryker` against discovered unit-test projects when enabled
(with optional `--since <branch>` differential mode for fast PR mutation checks),
computes the mutation score (killed + timeout vs total detected/undetected), and
writes a uniform `stryker-report.json` consumed by `collate-report.py`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict


def parse_stryker_json(raw_data: Dict[str, Any], min_score: float = 80.0) -> Dict[str, Any]:
    counts = {"Killed": 0, "Survived": 0, "Timeout": 0, "NoCoverage": 0, "CompileError": 0, "Ignored": 0}
    files = raw_data.get("files") or {}
    for file_info in files.values():
        for mutant in file_info.get("mutants") or []:
            st = str(mutant.get("status", ""))
            if st in counts:
                counts[st] += 1

    detected = counts["Killed"] + counts["Timeout"]
    undetected = counts["Survived"] + counts["NoCoverage"]
    total = detected + undetected
    score = round((detected / total) * 100.0, 2) if total > 0 else 100.0

    return {
        "tool": "Stryker.NET",
        "skipped": False,
        "passed": score >= min_score,
        "mutation_score_pct": score,
        "min_threshold_pct": min_score,
        "killed": counts["Killed"],
        "timeout": counts["Timeout"],
        "survived": counts["Survived"],
        "no_coverage": counts["NoCoverage"],
        "ignored": counts["Ignored"],
        "total_mutants": total,
    }


def run_stryker(
    repo_root: Path,
    output_dir: Path,
    min_score: float = 80.0,
    enabled: bool = False,
    since_ref: str = "",
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / "stryker-report.json"

    if not enabled:
        rep = {
            "tool": "Stryker.NET",
            "skipped": True,
            "passed": True,
            "reason": "Disabled (enable oss_tools.enable_stryker_mutation in devsecops.config.json or pass --enabled)",
        }
        out_file.write_text(json.dumps(rep, indent=2), encoding="utf-8")
        return rep

    stryker_bin = shutil.which("dotnet-stryker")
    dotnet_bin = shutil.which("dotnet")
    if not dotnet_bin and not stryker_bin:
        rep = {
            "tool": "Stryker.NET",
            "skipped": True,
            "passed": True,
            "reason": "dotnet-stryker not installed (dotnet tool install -g dotnet-stryker)",
        }
        out_file.write_text(json.dumps(rep, indent=2), encoding="utf-8")
        return rep

    stryker_out = output_dir / "stryker-raw"
    stryker_out.mkdir(parents=True, exist_ok=True)
    cmd = ([stryker_bin] if stryker_bin else [dotnet_bin, "stryker"]) + [
        "--reporter",
        "json",
        "--output",
        str(stryker_out),
    ]
    if since_ref:
        cmd.append(f"--since:{since_ref}")

    res = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True)
    json_reports = sorted(stryker_out.rglob("mutation-report.json"))
    if json_reports:
        parsed = json.loads(json_reports[-1].read_text(encoding="utf-8"))
        rep = parse_stryker_json(parsed, min_score=min_score)
        if since_ref:
            rep["since"] = since_ref
    else:
        rep = {
            "tool": "Stryker.NET",
            "skipped": res.returncode != 0 and "No command could be found matching this name: stryker" in res.stderr,
            "passed": res.returncode == 0,
            "mutation_score_pct": 0.0,
            "min_threshold_pct": min_score,
            "stderr": (res.stdout + "\n" + res.stderr)[-600:].strip(),
        }
        if rep["skipped"]:
            rep["passed"] = True
            rep["reason"] = "dotnet-stryker tool not installed (dotnet tool install -g dotnet-stryker)"

    out_file.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return rep


def main() -> int:
    parser = argparse.ArgumentParser(description="Stryker.NET Mutation Testing Runner")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--min-score", type=float, default=80.0)
    parser.add_argument("--enabled", action="store_true")
    parser.add_argument("--since", default="", help="Optional Git ref (e.g. main) for differential PR mutation testing")
    args = parser.parse_args()

    rep = run_stryker(
        args.repo_root,
        args.output_dir,
        min_score=args.min_score,
        enabled=args.enabled,
        since_ref=args.since,
    )
    print(json.dumps(rep, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
