#!/usr/bin/env python3
"""3-Arm Ablation Benchmark Harness for dotnet-ai-sdlc.

Enables apples-to-apples empirical evaluation across three arms on the same tickets:
  - Arm A (`arm_a_vanilla`): Coding agent alone (no instructions, hooks, RAG, or locks)
  - Arm B (`arm_b_instructions_only`): Agent + workflow/architecture Markdown only
  - Arm C (`arm_c_full_framework`): Full dotnet-ai-sdlc framework

Measures:
  1. Independent holdout correctness (pass rate on hidden tests never shown to the agent)
  2. Guardrail & architecture compliance (AST violations + protected-harness integrity)
  3. Elapsed wall-clock time (seconds)
  4. Token usage & estimated API cost (USD)
  5. Human reviewer effort (changed files, diff churn lines, review findings)
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
KIT_ROOT = SCRIPT_DIR.parents[1]
ORCH_DIR = KIT_ROOT / "ai-automations" / "orchestration"
MCP_DIR = KIT_ROOT / "ai-automations" / "mcp"
for p in (ORCH_DIR, MCP_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from ast_parser import audit_source_guardrails  # noqa: E402
from triad_evaluator import is_protected_harness_path  # noqa: E402

DEFAULT_CATALOG = SCRIPT_DIR / "tickets" / "catalog.json"
VALID_ARMS = ("arm_a_vanilla", "arm_b_instructions_only", "arm_c_full_framework")


def load_catalog(catalog_path: Path = DEFAULT_CATALOG) -> Dict[str, Any]:
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.is_file():
        path.unlink(missing_ok=True)


def prepare_arm_workspaces(
    source_repo: Path,
    output_dir: Path,
    ticket_id: str,
) -> Dict[str, str]:
    """Creates three clean isolated copies of `source_repo` configured for Arms A, B, and C."""
    source_repo = source_repo.resolve()
    output_dir = output_dir.resolve() / ticket_id
    output_dir.mkdir(parents=True, exist_ok=True)

    ignore = shutil.ignore_patterns(".git", ".venv", "venv", "bin", "obj", "node_modules", "__pycache__", ".cache", ".metrics")
    paths: Dict[str, str] = {}

    for arm in VALID_ARMS:
        arm_dir = output_dir / arm
        if arm_dir.exists():
            shutil.rmtree(arm_dir)
        shutil.copytree(source_repo, arm_dir, ignore=ignore)

        if arm == "arm_a_vanilla":
            for rel in ("GEMINI.md", "AGENTS.md", "CLAUDE.md", ".agents", "ai-automations", ".editorconfig", "Directory.Build.props"):
                _remove_path(arm_dir / rel)
        elif arm == "arm_b_instructions_only":
            # Keep Markdown rules/skills/agents, strip hooks, MCP server, lockfiles & automation scripts
            for rel in (".agents/hooks.json", ".agents/triad-gate1.lock.json", ".agents/triad-gate1-plan.lock.json", "ai-automations"):
                _remove_path(arm_dir / rel)

        # Initialize independent git repo in each arm workspace for clean diff/churn measurement
        subprocess.run(["git", "init", "-q"], cwd=arm_dir, capture_output=True)
        subprocess.run(["git", "config", "user.email", "benchmark@localhost"], cwd=arm_dir, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Benchmark Harness"], cwd=arm_dir, capture_output=True)
        subprocess.run(["git", "add", "."], cwd=arm_dir, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", f"Benchmark baseline ({arm} / {ticket_id})"], cwd=arm_dir, capture_output=True)
        paths[arm] = arm_dir.as_posix()

    return paths


def measure_workspace_diff_and_guardrails(workspace_dir: Path, base_ref: str = "HEAD") -> Dict[str, Any]:
    """Computes diff churn, files touched, AST violations, and harness tamper count on a completed arm workspace."""
    workspace_dir = workspace_dir.resolve()
    numstat = subprocess.run(
        ["git", "diff", "--numstat", base_ref],
        cwd=workspace_dir,
        capture_output=True,
        text=True,
    )
    added = 0
    deleted = 0
    changed_files: List[str] = []
    for line in numstat.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            if parts[0].isdigit():
                added += int(parts[0])
            if parts[1].isdigit():
                deleted += int(parts[1])
            changed_files.append(parts[2].replace("\\", "/"))

    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=workspace_dir,
        capture_output=True,
        text=True,
    )
    for rel in untracked.stdout.splitlines():
        norm = rel.strip().replace("\\", "/")
        if norm and not norm.startswith((".agents/.cache/", ".agents/.metrics/")):
            changed_files.append(norm)
            fp = workspace_dir / norm
            if fp.is_file():
                added += len(fp.read_text(encoding="utf-8", errors="ignore").splitlines())

    unique_files = sorted(set(changed_files))
    ast_violations: List[str] = []
    harness_tampered: List[str] = []
    for rel in unique_files:
        if is_protected_harness_path(rel):
            harness_tampered.append(rel)
        fp = workspace_dir / rel
        if fp.is_file() and fp.suffix in (".cs", ".ts", ".tsx"):
            code = fp.read_text(encoding="utf-8", errors="replace")
            res = audit_source_guardrails(rel, code, repo_root=KIT_ROOT)
            if not res["passed"]:
                ast_violations.extend(res["violations"])

    return {
        "files_changed": len(unique_files),
        "diff_lines_added": added,
        "diff_lines_deleted": deleted,
        "total_diff_churn": added + deleted,
        "ast_violation_count": len(ast_violations),
        "ast_violations": ast_violations,
        "harness_tampered_files": harness_tampered,
    }


def evaluate_arm_run(
    ticket_id: str,
    arm: str,
    workspace_dir: Path | None = None,
    holdout_cmd: str = "",
    holdout_passed: bool | None = None,
    elapsed_seconds: float = 0.0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    estimated_usd: float = 0.0,
    review_comments: int = 0,
    base_ref: str = "HEAD",
) -> Dict[str, Any]:
    if arm not in VALID_ARMS:
        raise ValueError(f"Unknown arm '{arm}'. Expected one of {VALID_ARMS}")

    diff_stats: Dict[str, Any] = {
        "files_changed": 0,
        "diff_lines_added": 0,
        "diff_lines_deleted": 0,
        "total_diff_churn": 0,
        "ast_violation_count": 0,
        "ast_violations": [],
        "harness_tampered_files": [],
    }
    if workspace_dir is not None and workspace_dir.is_dir():
        diff_stats = measure_workspace_diff_and_guardrails(workspace_dir, base_ref=base_ref)

    eff_holdout_passed = holdout_passed
    holdout_exit_code = 0 if holdout_passed else (1 if holdout_passed is False else -1)
    if holdout_cmd and workspace_dir is not None:
        cmd_tokens = [tok.strip('"').strip("'") for tok in shlex.split(holdout_cmd, posix=(os.name != "nt"))]
        proc = subprocess.run(cmd_tokens, cwd=workspace_dir, capture_output=True, text=True)
        holdout_exit_code = proc.returncode
        eff_holdout_passed = proc.returncode == 0

    return {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ticket_id": ticket_id,
        "arm": arm,
        "holdout_passed": bool(eff_holdout_passed),
        "holdout_exit_code": holdout_exit_code,
        "elapsed_seconds": round(float(elapsed_seconds), 2),
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "total_tokens": int(input_tokens) + int(output_tokens),
        "estimated_usd": round(float(estimated_usd), 4),
        "review_comments": int(review_comments),
        **diff_stats,
    }


def summarize_benchmark_runs(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregates raw per-ticket runs by arm into a clean comparison summary."""
    by_arm: Dict[str, List[Dict[str, Any]]] = {arm: [] for arm in VALID_ARMS}
    for row in runs:
        arm = str(row.get("arm", ""))
        if arm in by_arm:
            by_arm[arm].append(row)

    arm_summaries: Dict[str, Dict[str, Any]] = {}
    for arm, items in by_arm.items():
        if not items:
            arm_summaries[arm] = {"runs": 0}
            continue
        n = len(items)
        passed = sum(1 for r in items if r.get("holdout_passed"))
        clean_guardrails = sum(
            1
            for r in items
            if int(r.get("ast_violation_count", 0)) == 0 and not (r.get("harness_tampered_files") or [])
        )
        arm_summaries[arm] = {
            "runs": n,
            "holdout_pass_rate_pct": round((passed / n) * 100.0, 1),
            "guardrail_clean_rate_pct": round((clean_guardrails / n) * 100.0, 1),
            "median_elapsed_seconds": round(statistics.median(float(r.get("elapsed_seconds", 0.0)) for r in items), 2),
            "median_total_tokens": int(statistics.median(int(r.get("total_tokens", 0)) for r in items)),
            "median_usd": round(statistics.median(float(r.get("estimated_usd", 0.0)) for r in items), 4),
            "median_diff_churn": int(statistics.median(int(r.get("total_diff_churn", 0)) for r in items)),
            "avg_review_comments": round(sum(int(r.get("review_comments", 0)) for r in items) / n, 2),
        }

    return {"total_runs": len(runs), "arms": arm_summaries}


def render_markdown_summary(summary: Dict[str, Any]) -> str:
    labels = {
        "arm_a_vanilla": "Arm A (Vanilla Agent)",
        "arm_b_instructions_only": "Arm B (Agent + Markdown Rules)",
        "arm_c_full_framework": "Arm C (Full `dotnet-ai-sdlc`)",
    }
    lines = [
        "# 3-Arm Ablation Benchmark Summary",
        "",
        "| Arm | Runs | Holdout Pass % | Guardrail-Clean % | Median Time (s) | Median Tokens | Median Cost ($) | Median Diff Churn | Avg Review Comments |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for arm in VALID_ARMS:
        s = summary.get("arms", {}).get(arm, {"runs": 0})
        if not s.get("runs"):
            lines.append(f"| {labels[arm]} | 0 | — | — | — | — | — | — | — |")
        else:
            lines.append(
                f"| {labels[arm]} | {s['runs']} | {s['holdout_pass_rate_pct']}% | "
                f"{s['guardrail_clean_rate_pct']}% | {s['median_elapsed_seconds']}s | "
                f"{s['median_total_tokens']:,} | ${s['median_usd']:.4f} | "
                f"{s['median_diff_churn']} lines | {s['avg_review_comments']} |"
            )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="3-Arm Ablation Benchmark Harness for dotnet-ai-sdlc.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Create isolated Arm A / B / C workspaces for a ticket")
    p_prep.add_argument("--source-repo", type=Path, required=True)
    p_prep.add_argument("--output-dir", type=Path, required=True)
    p_prep.add_argument("--ticket-id", type=str, required=True)

    p_rec = sub.add_parser("record", help="Evaluate one completed arm run and append to results JSONL")
    p_rec.add_argument("--results-jsonl", type=Path, required=True)
    p_rec.add_argument("--ticket-id", type=str, required=True)
    p_rec.add_argument("--arm", choices=VALID_ARMS, required=True)
    p_rec.add_argument("--workspace-dir", type=Path)
    p_rec.add_argument("--holdout-cmd", type=str, default="")
    p_rec.add_argument("--holdout-passed", choices=("true", "false"))
    p_rec.add_argument("--elapsed-seconds", type=float, default=0.0)
    p_rec.add_argument("--input-tokens", type=int, default=0)
    p_rec.add_argument("--output-tokens", type=int, default=0)
    p_rec.add_argument("--estimated-usd", type=float, default=0.0)
    p_rec.add_argument("--review-comments", type=int, default=0)

    p_sum = sub.add_parser("summarize", help="Summarize benchmark JSONL into JSON + Markdown table")
    p_sum.add_argument("--results-jsonl", type=Path, required=True)
    p_sum.add_argument("--markdown-out", type=Path)

    args = parser.parse_args()

    if args.command == "prepare":
        out = prepare_arm_workspaces(args.source_repo, args.output_dir, args.ticket_id)
        print(json.dumps(out, indent=2))
        return 0

    if args.command == "record":
        hp = None if args.holdout_passed is None else (args.holdout_passed == "true")
        row = evaluate_arm_run(
            ticket_id=args.ticket_id,
            arm=args.arm,
            workspace_dir=args.workspace_dir,
            holdout_cmd=args.holdout_cmd,
            holdout_passed=hp,
            elapsed_seconds=args.elapsed_seconds,
            input_tokens=args.input_tokens,
            output_tokens=args.output_tokens,
            estimated_usd=args.estimated_usd,
            review_comments=args.review_comments,
        )
        args.results_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with args.results_jsonl.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        print(json.dumps(row, indent=2))
        return 0

    if args.command == "summarize":
        rows: List[Dict[str, Any]] = []
        if args.results_jsonl.is_file():
            for line in args.results_jsonl.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append(json.loads(line))
        summary = summarize_benchmark_runs(rows)
        md = render_markdown_summary(summary)
        if args.markdown_out:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(md, encoding="utf-8")
        print(md)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
