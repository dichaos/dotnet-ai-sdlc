#!/usr/bin/env python3
"""Generic .NET (NuGet) + npm Software Composition Analysis (SCA) Runner.

Runs `dotnet list <sln> package --vulnerable --include-transitive --format json`
and optional `npm audit --json` across discovered frontend manifests, emitting `sca-report.json`.
Fails closed on scanner errors (non-empty `errors` always fails the gate).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

ORCH_DIR = Path(__file__).resolve().parents[2] / "ai-automations" / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import discover_solution, load_devsecops_config  # noqa: E402


def parse_dotnet_vulnerable_json(raw_json: str) -> List[Dict[str, Any]]:
    vulns: List[Dict[str, Any]] = []
    if not raw_json.strip().startswith("{"):
        return vulns
    data = json.loads(raw_json)
    for proj in data.get("projects", []):
        proj_name = Path(proj.get("path", "")).name
        for fw in proj.get("frameworks", []):
            for section in ("topLevelPackages", "transitivePackages"):
                for pkg in fw.get(section, []):
                    for v in pkg.get("vulnerabilities", []):
                        vulns.append(
                            {
                                "ecosystem": "nuget",
                                "project": proj_name,
                                "package": pkg.get("id", ""),
                                "version": pkg.get("resolvedVersion", ""),
                                "severity": str(v.get("severity", "UNKNOWN")).upper(),
                                "advisory_url": v.get("advisoryurl", ""),
                            }
                        )
    return vulns


def parse_npm_audit_json(raw_json: str) -> List[Dict[str, Any]]:
    vulns: List[Dict[str, Any]] = []
    if not raw_json.strip().startswith("{"):
        return vulns
    data = json.loads(raw_json)
    for pkg_name, details in (data.get("vulnerabilities") or {}).items():
        if not isinstance(details, dict):
            continue
        sev = str(details.get("severity", "unknown")).upper()
        vulns.append(
            {
                "ecosystem": "npm",
                "project": "frontend",
                "package": pkg_name,
                "version": str(details.get("range", "")),
                "severity": sev,
                "advisory_url": "",
            }
        )
    return vulns


def run_sca_scan(
    repo_root: Path,
    output_dir: Path,
    blocking_severities: tuple[str, ...] = ("CRITICAL", "HIGH"),
) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    cfg = load_devsecops_config(repo_root=repo_root)
    findings: List[Dict[str, Any]] = []
    errors: List[str] = []

    sln_path = discover_solution(repo_root, cfg)
    dotnet_bin = shutil.which("dotnet")
    if sln_path and dotnet_bin:
        try:
            res = subprocess.run(
                [dotnet_bin, "list", str(sln_path), "package", "--vulnerable", "--include-transitive", "--format", "json"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if res.stdout.strip().startswith("{"):
                findings.extend(parse_dotnet_vulnerable_json(res.stdout))
            elif res.returncode != 0:
                errors.append(f"dotnet list package --vulnerable failed (rc={res.returncode}): {res.stderr.strip()[:240]}")
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"dotnet SCA error: {exc}")

    web_rel = str(cfg.get("frontend_path", "")).strip()
    npm_dir = (repo_root / web_rel) if web_rel and (repo_root / web_rel / "package.json").is_file() else None
    npm_bin = shutil.which("npm")
    if npm_dir and (npm_dir / "package-lock.json").is_file() and npm_bin:
        try:
            res = subprocess.run(
                [npm_bin, "audit", "--json", "--omit=dev"],
                cwd=npm_dir,
                capture_output=True,
                text=True,
                timeout=45,
            )
            if res.stdout.strip().startswith("{"):
                findings.extend(parse_npm_audit_json(res.stdout))
            elif res.returncode != 0:
                errors.append(f"npm audit failed (rc={res.returncode}): {res.stderr.strip()[:240]}")
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"npm audit error: {exc}")

    blocking = [f for f in findings if f.get("severity", "").upper() in blocking_severities]
    # Fail closed on BOTH blocking CVEs and scanner execution errors
    report: Dict[str, Any] = {
        "passed": len(blocking) == 0 and len(errors) == 0,
        "blocking_severities": list(blocking_severities),
        "total_vulnerabilities": len(findings),
        "blocking_count": len(blocking),
        "vulnerabilities": findings,
        "errors": errors,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "sca-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Generic .NET + npm Native SCA Scanner")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    args = parser.parse_args()

    rep = run_sca_scan(args.repo_root, args.output_dir)
    print(json.dumps(rep, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
