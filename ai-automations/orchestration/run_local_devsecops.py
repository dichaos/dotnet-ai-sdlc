#!/usr/bin/env python3
"""Cross-Platform Local .NET DevSecOps Gate.

Runs deterministic local security & quality verification for £0.00:
1. SAST: Local Opengrep / Semgrep CLI or ephemeral Docker `semgrep/semgrep`
   (`p/owasp-top-ten`, `p/security-audit`, `csharp-solid-rules.yml`, `custom-architecture.yml`).
2. SCA: Ephemeral Docker `aquasec/trivy`, native `run-sca-scan.py` (NuGet/npm), and `sca_command`.
3. Zero-Copyleft License Check: `run-license-check.py` across NuGet & npm manifests.
4. Dependency & .NET LTS Freshness Audit: `check_and_update_dependencies.py`.
5. DAST: Ephemeral Docker `zaproxy/zap-stable` `zap-api-scan.py` against OpenAPI JSON.
6. Differential Coverage: `diff-cover` enforcing >= configured line coverage on changed lines.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from ai_sdlc_common import PINNED_IMAGES, load_devsecops_config as _load_common_config  # noqa: E402


def load_devsecops_config(config_path: Path) -> Dict[str, Any]:
    return _load_common_config(config_path=config_path)


def _resolve_rule_configs(repo_root: Path, custom_rules: Path, in_docker: bool) -> List[str]:
    prefix = "/src/" if in_docker else f"{repo_root.resolve().as_posix()}/"
    configs = ["p/owasp-top-ten", "p/security-audit"]
    candidates = [
        repo_root / "deployments" / "static-analysis" / "csharp-solid-rules.yml",
        custom_rules if custom_rules.is_absolute() else repo_root / custom_rules,
    ]
    for cand in candidates:
        if cand.is_file():
            try:
                rel = cand.resolve().relative_to(repo_root.resolve()).as_posix()
                configs.append(f"{prefix}{rel}")
            except ValueError:
                if not in_docker:
                    configs.append(str(cand.resolve()))
    return configs


def run_semgrep(repo_root: Path, custom_rules: Path, engine: str = "auto") -> Dict[str, Any]:
    opengrep_bin = shutil.which("opengrep")
    semgrep_bin = shutil.which("semgrep")
    docker_bin = shutil.which("docker")

    # Prefer full OWASP Top 10 + Security Audit parity (semgrep CLI -> pinned Docker -> opengrep)
    selected_engine = engine.lower()
    if selected_engine == "auto":
        if semgrep_bin:
            selected_engine = "semgrep-cli"
        elif docker_bin:
            selected_engine = "semgrep-docker"
        elif opengrep_bin:
            selected_engine = "opengrep"
        else:
            return {
                "passed": False,
                "engine": "none",
                "finding_count": 0,
                "findings": [],
                "stderr": "Neither semgrep, docker, nor opengrep is available on PATH.",
            }

    if selected_engine == "opengrep" and opengrep_bin:
        cmd = [opengrep_bin, "scan"]
        community_dir = Path(os.environ.get("OPENGREP_RULES_DIR", str(repo_root / "ai-automations" / "rules" / "community")))
        if community_dir.is_dir():
            cmd.extend(["--config", str(community_dir)])
        for cfg in _resolve_rule_configs(repo_root, custom_rules, in_docker=False):
            if not cfg.startswith("p/"):
                cmd.extend(["--config", cfg])
        if len(cmd) == 2:
            cmd.extend(["--config", "auto"])
        cmd.extend(["--error", "--json", str(repo_root.resolve())])
    elif selected_engine == "semgrep-cli" and semgrep_bin:
        cmd = [semgrep_bin, "scan"]
        for cfg in _resolve_rule_configs(repo_root, custom_rules, in_docker=False):
            cmd.extend(["--config", cfg])
        cmd.extend(["--error", "--json", str(repo_root.resolve())])
    else:
        cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{repo_root.resolve()}:/src:ro",
            PINNED_IMAGES["semgrep"],
            "semgrep",
            "scan",
        ]
        for cfg in _resolve_rule_configs(repo_root, custom_rules, in_docker=True):
            cmd.extend(["--config", cfg])
        cmd.extend(["--error", "--json", "/src"])
        selected_engine = "semgrep-docker"

    res = subprocess.run(cmd, capture_output=True, text=True)
    findings: List[Dict[str, Any]] = []
    try:
        parsed = json.loads(res.stdout)
        findings = [
            {
                "rule_id": r.get("check_id"),
                "path": r.get("path"),
                "line": r.get("start", {}).get("line"),
                "severity": r.get("extra", {}).get("severity"),
                "message": r.get("extra", {}).get("message"),
            }
            for r in parsed.get("results", [])
        ]
    except json.JSONDecodeError:
        pass

    return {
        "passed": res.returncode == 0,
        "engine": selected_engine,
        "finding_count": len(findings),
        "findings": findings[:25],
        "stderr": res.stderr[-800:].strip() if res.returncode != 0 else "",
    }


def run_sca(
    repo_root: Path,
    sca_cmd: str = "",
    severity: str = "HIGH,CRITICAL",
    use_trivy: bool = True,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "passed": True,
        "trivy": {"skipped": not use_trivy, "passed": True, "vulnerabilities": []},
        "native_audit": {"skipped": True, "passed": True},
        "custom_audit": {"skipped": not bool(sca_cmd), "passed": True},
    }

    if use_trivy:
        cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{repo_root.resolve()}:/src:ro",
            PINNED_IMAGES["trivy"],
            "fs",
            "--scanners",
            "vuln",
            "--severity",
            severity,
            "--exit-code",
            "1",
            "--format",
            "json",
            "/src",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        vulns: List[Dict[str, Any]] = []
        try:
            parsed = json.loads(res.stdout)
            for target in parsed.get("Results", []):
                for v in target.get("Vulnerabilities") or []:
                    vulns.append(
                        {
                            "target": target.get("Target"),
                            "pkg": v.get("PkgName"),
                            "installed": v.get("InstalledVersion"),
                            "fixed": v.get("FixedVersion", ""),
                            "severity": v.get("Severity"),
                            "cve": v.get("VulnerabilityID"),
                        }
                    )
        except json.JSONDecodeError:
            pass

        trivy_passed = res.returncode == 0
        result["trivy"] = {
            "passed": trivy_passed,
            "vulnerability_count": len(vulns),
            "vulnerabilities": vulns[:25],
            "stderr": res.stderr[-800:].strip() if not trivy_passed else "",
        }
        if not trivy_passed:
            result["passed"] = False

    native_sca = repo_root / "deployments" / "security-checks" / "run-sca-scan.py"
    if native_sca.is_file():
        native_out = repo_root / "reports"
        native_out.mkdir(parents=True, exist_ok=True)
        native_res = subprocess.run(
            [sys.executable, str(native_sca), "--repo-root", str(repo_root), "--output-dir", str(native_out)],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        native_passed = native_res.returncode == 0
        result["native_audit"] = {
            "skipped": False,
            "passed": native_passed,
            "output": (native_res.stdout + "\n" + native_res.stderr)[-1500:].strip(),
        }
        if not native_passed:
            result["passed"] = False

    if sca_cmd:
        custom_res = subprocess.run(shlex.split(sca_cmd), cwd=repo_root, capture_output=True, text=True)
        custom_passed = custom_res.returncode == 0
        result["custom_audit"] = {
            "skipped": False,
            "command": sca_cmd,
            "passed": custom_passed,
            "output": (custom_res.stdout + "\n" + custom_res.stderr)[-1500:].strip(),
        }
        if not custom_passed:
            result["passed"] = False

    return result


def run_license_gate(repo_root: Path, reports_dir: Path) -> Dict[str, Any]:
    script = repo_root / "deployments" / "security-checks" / "run-license-check.py"
    if not script.is_file():
        return {"skipped": True, "passed": True}
    reports_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(repo_root), "--output-dir", str(reports_dir)],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    return {
        "skipped": False,
        "passed": res.returncode == 0,
        "output": (res.stdout + "\n" + res.stderr)[-1200:].strip(),
    }


def run_dependency_audit(repo_root: Path, reports_dir: Path) -> Dict[str, Any]:
    script = Path(__file__).resolve().parent / "check_and_update_dependencies.py"
    if not script.is_file():
        return {"skipped": True, "passed": True}
    reports_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(repo_root), "--output-dir", str(reports_dir), "--json"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    return {
        "skipped": False,
        "passed": res.returncode == 0,
        "output": (res.stdout + "\n" + res.stderr)[-1200:].strip(),
    }


def run_oss_tools_gate(repo_root: Path, reports_dir: Path, target_url: str = "") -> Dict[str, Any]:
    script = repo_root / "deployments" / "security-checks" / "run-oss-security-tools.py"
    if not script.is_file():
        return {"skipped": True, "passed": True}
    reports_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(script), "--repo-root", str(repo_root), "--output-dir", str(reports_dir)]
    if target_url:
        cmd.extend(["--target-url", target_url])
    res = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True)
    try:
        return json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"passed": res.returncode == 0}
    except json.JSONDecodeError:
        return {"passed": res.returncode == 0, "output": res.stderr[-800:]}


def run_zap_api_scan(repo_root: Path, openapi_url: str, reports_dir: Path) -> Dict[str, Any]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_file = reports_dir / "zap-api-report.json"

    cmd = ["docker", "run", "--rm"]
    if platform.system().lower() == "linux":
        cmd.extend(["--add-host=host.docker.internal:host-gateway"])

    cmd.extend(["-v", f"{reports_dir.resolve()}:/zap/wrk"])
    zap_conf = repo_root / "deployments" / "security-checks" / "zap" / "zap-baseline.conf"
    if zap_conf.is_file():
        (reports_dir / "zap-baseline.conf").write_text(zap_conf.read_text(encoding="utf-8"), encoding="utf-8")
        cmd.extend([PINNED_IMAGES["zap"], "zap-api-scan.py", "-t", openapi_url, "-f", "openapi", "-c", "zap-baseline.conf", "-J", "zap-api-report.json"])
    else:
        cmd.extend([PINNED_IMAGES["zap"], "zap-api-scan.py", "-t", openapi_url, "-f", "openapi", "-J", "zap-api-report.json"])
    zap_auth = os.environ.get("ZAP_AUTH_HEADER_VALUE", "").strip()
    if zap_auth:
        zap_hdr = os.environ.get("ZAP_AUTH_HEADER_NAME", "Authorization").strip() or "Authorization"
        cmd.extend(
            [
                "-z",
                f"-config replacer.full_list(0).description=auth -config replacer.full_list(0).enabled=true "
                f"-config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstr={zap_hdr} "
                f"-config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement={zap_auth}",
            ]
        )

    res = subprocess.run(cmd, capture_output=True, text=True)
    alerts: List[Dict[str, Any]] = []
    if report_file.is_file():
        try:
            zap_data = json.loads(report_file.read_text(encoding="utf-8"))
            for site in zap_data.get("site", []):
                for alert in site.get("alerts", []):
                    alerts.append(
                        {
                            "name": alert.get("name"),
                            "riskdesc": alert.get("riskdesc"),
                            "count": alert.get("count"),
                            "solution": alert.get("solution", "")[:240],
                        }
                    )
        except json.JSONDecodeError:
            pass

    high_or_med = [a for a in alerts if a.get("riskdesc", "").startswith(("High", "Medium"))]
    return {
        "passed": len(high_or_med) == 0 and res.returncode in (0, 2),
        "high_medium_count": len(high_or_med),
        "alerts": alerts[:25],
        "report_path": report_file.as_posix(),
    }


def run_diff_coverage(
    repo_root: Path,
    coverage_xml: Path,
    compare_branch: str = "main",
    min_percent: int = 90,
) -> Dict[str, Any]:
    xml_targets: List[str] = []
    if coverage_xml.is_dir():
        xml_targets = [str(p) for p in sorted(coverage_xml.rglob("coverage.cobertura.xml"))]
    elif coverage_xml.is_file():
        xml_targets = [str(coverage_xml)]

    if not xml_targets:
        return {
            "passed": False,
            "error": f"Coverage XML not found at '{coverage_xml}'. Run your test suite with Cobertura coverage first.",
        }

    cmd = [
        sys.executable,
        "-m",
        "diff_cover.diff_cover_tool",
        *xml_targets,
        "--compare-branch",
        compare_branch,
        "--fail-under",
        str(min_percent),
    ]
    res = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True)
    return {
        "passed": res.returncode == 0,
        "min_percent": min_percent,
        "coverage_files": len(xml_targets),
        "output": (res.stdout + "\n" + res.stderr)[-1500:].strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Local .NET DevSecOps Gate (SAST + SCA + License + Deps + DAST + Diff-Cover)")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, default=Path("ai-automations/rules/devsecops.config.json"))
    parser.add_argument("--custom-rules", type=Path, default=Path("ai-automations/rules/custom-architecture.yml"))
    parser.add_argument("--openapi-url", default="")
    parser.add_argument("--coverage-xml", type=Path, default=Path("reports/coverage.cobertura.xml"))
    parser.add_argument("--compare-branch", default="main")
    parser.add_argument("--min-coverage", type=int, default=90)
    parser.add_argument("--sca-cmd", default="", help="Optional custom package audit command")
    parser.add_argument("--sca-severity", default="HIGH,CRITICAL", help="Trivy severity threshold")
    parser.add_argument("--sast-engine", default="", help="auto | opengrep | semgrep-cli | semgrep-docker")
    parser.add_argument("--skip-sast", action="store_true")
    parser.add_argument("--skip-sca", action="store_true")
    parser.add_argument("--skip-trivy", action="store_true")
    parser.add_argument("--skip-license", action="store_true")
    parser.add_argument("--skip-deps", action="store_true")
    parser.add_argument("--skip-oss-tools", action="store_true")
    parser.add_argument("--skip-dast", action="store_true")
    parser.add_argument("--skip-coverage", action="store_true")
    args = parser.parse_args()

    cfg = load_devsecops_config(args.repo_root / args.config if not args.config.is_absolute() else args.config)
    effective_sca_cmd = args.sca_cmd or str(cfg.get("sca_command", "")).strip()
    effective_severity = str(cfg.get("sca_severity", args.sca_severity))
    effective_openapi = args.openapi_url or str(cfg.get("openapi_url", "http://host.docker.internal:5000/swagger/v1/swagger.json"))
    effective_engine = args.sast_engine or str(cfg.get("sast_engine", "auto"))

    reports_dir = args.repo_root / "reports"
    summary: Dict[str, Any] = {
        "sast": {"skipped": True, "passed": True}
        if args.skip_sast
        else run_semgrep(args.repo_root, args.custom_rules, engine=effective_engine),
        "sca": {"skipped": True, "passed": True}
        if args.skip_sca
        else run_sca(
            args.repo_root,
            sca_cmd=effective_sca_cmd,
            severity=effective_severity,
            use_trivy=not args.skip_trivy,
        ),
        "license": {"skipped": True, "passed": True}
        if args.skip_license
        else run_license_gate(args.repo_root, reports_dir),
        "dependencies": {"skipped": True, "passed": True}
        if args.skip_deps
        else run_dependency_audit(args.repo_root, reports_dir),
        "oss_tools": {"skipped": True, "passed": True}
        if args.skip_oss_tools
        else run_oss_tools_gate(args.repo_root, reports_dir, target_url=str(cfg.get("health_url", ""))),
        "dast": {"skipped": True, "passed": True}
        if args.skip_dast
        else run_zap_api_scan(args.repo_root, effective_openapi, reports_dir),
        "diff_coverage": {"skipped": True, "passed": True}
        if args.skip_coverage
        else run_diff_coverage(args.repo_root, args.coverage_xml, args.compare_branch, args.min_coverage),
    }
    summary["all_passed"] = all(
        section.get("passed", False)
        for section in (
            summary["sast"],
            summary["sca"],
            summary["license"],
            summary["dependencies"],
            summary["oss_tools"],
            summary["dast"],
            summary["diff_coverage"],
        )
    )
    print(json.dumps(summary, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
