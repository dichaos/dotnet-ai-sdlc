#!/usr/bin/env python3
"""Unified Cross-Platform Master CI Quality & Security Gate Runner (`deployments/ci_gate.py`).

Replaces duplicated Bash/PowerShell orchestration logic across Linux, macOS, and Windows:
  - Fail-fast schema validation of `devsecops.config.json` & `deploy.config.json`
  - Optional Stage 0 pre-deploy AI agent checks (`--with-pre-agents`)
  - Automatic daily report retention (keeps latest 10 dated report directories)
  - Optional Python `ruff` zero-warning check (when installed)
  - Living Memory (`#ai-pin` / `#ai-ignore`) hygiene audit
  - Stage 1: Static Analysis, Zero-Warning Build, Test Pyramid & Cobertura Coverage
  - Stage 2: Security & Compliance Gate (SCA, Gitleaks, DevSkim, OSV, Syft, Grype, Trivy IaC, OpenAPI Diff, License, SAST, DAST)
  - Release Gate HTML & Markdown Summary Collator (`--fail-on-gate`)
  - Stage 3: Pluggable Local / SSH / Cloud Deployment (unless `--skip-deploy`)

Thin wrappers `deployments/ci-gate.sh` and `deployments/ci-gate.ps1` delegate directly here.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List

REPO_ROOT = Path(__file__).resolve().parents[1]
ORCH_DIR = REPO_ROOT / "ai-automations" / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import read_json_file, validate_deploy_config, validate_devsecops_config  # noqa: E402


def _run_step(cmd: List[str], cwd: Path, env: dict[str, str], allow_fail: bool = False) -> int:
    proc = subprocess.run(cmd, cwd=cwd, env=env)
    if proc.returncode != 0 and not allow_fail:
        raise SystemExit(proc.returncode)
    return proc.returncode


def _rotate_reports(reports_root: Path, keep_days: int = 10) -> None:
    if not reports_root.is_dir():
        return
    dated = sorted(
        (p for p in reports_root.iterdir() if p.is_dir() and len(p.name) == 10 and p.name[:4].isdigit()),
        key=lambda p: p.name,
        reverse=True,
    )
    for old_dir in dated[keep_days:]:
        shutil.rmtree(old_dir, ignore_errors=True)


def run_ci_gate(
    repo_root: Path,
    target: str = "local",
    skip_deploy: bool = False,
    with_pre_agents: bool = False,
    open_report: bool = False,
    keep_days: int = 10,
) -> int:
    repo_root = repo_root.resolve()
    today = datetime.now().strftime("%Y-%m-%d")
    reports_root = repo_root / "deployments" / "reports"
    report_dir = reports_root / today
    report_dir.mkdir(parents=True, exist_ok=True)

    py_exe = sys.executable
    env = dict(os.environ)
    env["PYTHON_BIN"] = py_exe
    is_win = os.name == "nt"

    print("===========================================================================")
    print("  Master CI Quality & Security Gate (.NET AI-SDLC)")
    print(f"  Repo   : {repo_root}")
    print(f"  Target : {target} (skip-deploy={'true' if skip_deploy else 'false'})")
    print(f"  Report : {report_dir}")
    print("===========================================================================")

    # Fail-fast configuration schema validation
    dev_cfg_path = repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    if dev_cfg_path.is_file():
        dev_errs = validate_devsecops_config(read_json_file(dev_cfg_path))
        if dev_errs:
            for err in dev_errs:
                print(f"[CONFIG ERROR] {err}", file=sys.stderr)
            return 2
    dep_cfg_path = repo_root / "deployments" / "deploy" / "deploy.config.json"
    if dep_cfg_path.is_file():
        dep_errs = validate_deploy_config(read_json_file(dep_cfg_path))
        if dep_errs:
            for err in dep_errs:
                print(f"[CONFIG ERROR] {err}", file=sys.stderr)
            return 2

    # Optional Python Ruff lint check when ruff is installed
    ruff_bin = shutil.which("ruff")
    if ruff_bin:
        print("[Stage 0b] Running Ruff Python static lint gate...")
        lint_targets = [str(repo_root / d) for d in ("ai-automations", "deployments") if (repo_root / d).is_dir()]
        if (repo_root / "install.py").is_file():
            lint_targets.append(str(repo_root / "install.py"))
        if lint_targets:
            _run_step([ruff_bin, "check", *lint_targets], cwd=repo_root, env=env)

    # Living Memory hygiene audit (advisory)
    hygiene_script = repo_root / "ai-automations" / "scripts" / "check_living_memory_hygiene.py"
    if hygiene_script.is_file():
        _run_step([py_exe, str(hygiene_script), "--repo-root", str(repo_root)], cwd=repo_root, env=env, allow_fail=True)

    # Optional Stage 0 Pre-Deploy Agents
    if with_pre_agents:
        ext = "ps1" if is_win else "sh"
        for stem in ("run-pre-deploy-docs-sync", "run-pre-deploy-sre-agent", "run-pre-deploy-qa-engineer"):
            sp = repo_root / "ai-automations" / "scripts" / f"{stem}.{ext}"
            if sp.is_file():
                cmd = (
                    ["pwsh", "-NoProfile", "-File", str(sp), "-Target", target, "-ReportDir", str(report_dir)]
                    if is_win
                    else ["bash", str(sp), "--target", target, "--report-dir", str(report_dir)]
                )
                _run_step(cmd, cwd=repo_root, env=env)

    _rotate_reports(reports_root, keep_days=keep_days)

    # Stage 1: Static Analysis, Zero-Warning Build, Test Pyramid & Cobertura Coverage
    s1_cmd = (
        ["pwsh", "-NoProfile", "-File", str(repo_root / "deployments" / "static-analysis" / "static-analysis.ps1"), "-ReportDir", str(report_dir)]
        if is_win
        else ["bash", str(repo_root / "deployments" / "static-analysis" / "static-analysis.sh"), str(report_dir)]
    )
    _run_step(s1_cmd, cwd=repo_root, env=env)

    # Stage 2: Security & Compliance Gate
    s2_cmd = (
        ["pwsh", "-NoProfile", "-File", str(repo_root / "deployments" / "security-checks" / "security-checks.ps1"), "-ReportDir", str(report_dir)]
        if is_win
        else ["bash", str(repo_root / "deployments" / "security-checks" / "security-checks.sh"), str(report_dir)]
    )
    _run_step(s2_cmd, cwd=repo_root, env=env)

    # Compile unified HTML Release Gate Report BEFORE deploying (--fail-on-gate enforces zero bypass)
    collate_cmd = [
        py_exe,
        str(repo_root / "deployments" / "reports" / "collate-report.py"),
        "--repo-root",
        str(repo_root),
        "--report-dir",
        str(report_dir),
        "--fail-on-gate",
    ]
    if open_report:
        collate_cmd.append("--open")
    _run_step(collate_cmd, cwd=repo_root, env=env)

    if skip_deploy:
        print(f"[PASS] CI Gate dry-run finished cleanly (--skip-deploy). Report: {report_dir / 'release-report.html'}")
        return 0

    # Stage 3: Execute configured local, SSH, or cloud/higher-environment deployment
    s3_cmd = (
        ["pwsh", "-NoProfile", "-File", str(repo_root / "deployments" / "deploy" / "deploy.ps1"), "-Target", target]
        if is_win
        else ["bash", str(repo_root / "deployments" / "deploy" / "deploy.sh"), target]
    )
    _run_step(s3_cmd, cwd=repo_root, env=env)
    print(f"[PASS] Full CI Gate + Deployment ({target}) completed successfully.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Unified Cross-Platform Master CI Quality & Security Gate.")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--target", type=str, default=os.environ.get("DEPLOY_TARGET", "local"))
    parser.add_argument("--skip-deploy", action="store_true")
    parser.add_argument("--with-pre-agents", action="store_true")
    parser.add_argument("--open-report", action="store_true")
    parser.add_argument("--keep-days", type=int, default=10)
    args = parser.parse_args()
    return run_ci_gate(
        repo_root=args.repo_root,
        target=args.target,
        skip_deploy=args.skip_deploy,
        with_pre_agents=args.with_pre_agents,
        open_report=args.open_report,
        keep_days=args.keep_days,
    )


if __name__ == "__main__":
    sys.exit(main())
