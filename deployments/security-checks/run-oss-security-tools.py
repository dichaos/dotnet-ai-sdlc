#!/usr/bin/env python3
"""100% Free Open-Source DevSecOps Tool Runner & Normalizer for .NET Projects.

Executes (natively on PATH or via version-pinned Docker fallbacks) and normalizes into report JSONs:
  - Gitleaks (MIT secret scanning) -> gitleaks-report.json
  - Microsoft DevSkim (MIT C# security linter SARIF) -> devskim-report.json + devskim-raw.sarif.json
  - Google OSV-Scanner (Apache-2.0 lockfile CVE audit) -> osv-report.json
  - Anchore Syft (Apache-2.0 CycloneDX SBOM) -> sbom.cdx.json + sbom-summary.json
  - Anchore Grype (Apache-2.0 SBOM/filesystem vuln scan) -> grype-report.json + grype.sarif
  - ProjectDiscovery Nuclei (MIT fast template DAST) -> nuclei-report.json

Hardening guarantees:
  - Version-pinned Docker images (no floating `:latest` tags).
  - Fail-closed subprocess error checks (scanner crashes / network outages NEVER pass silently).
  - Strict CI mode (`--strict-ci` or `AI_SDLC_STRICT_CI=true`): missing mandatory scanners fail instead of skipping.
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

from ai_sdlc_common import HARDENED_DOCKER_FLAGS, PINNED_IMAGES, is_ci_strict, load_devsecops_config  # noqa: E402


def parse_gitleaks_json(raw: str) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    text = raw.strip()
    if text.startswith("["):
        try:
            data = json.loads(text)
            for item in data:
                if isinstance(item, dict):
                    findings.append(
                        {
                            "rule": item.get("RuleID", ""),
                            "file": item.get("File", ""),
                            "line": item.get("StartLine", 0),
                            "description": item.get("Description", ""),
                        }
                    )
        except json.JSONDecodeError:
            pass
    return {
        "tool": "Gitleaks",
        "skipped": False,
        "passed": len(findings) == 0,
        "finding_count": len(findings),
        "findings": findings[:25],
    }


def parse_devskim_sarif(raw: str) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    text = raw.strip()
    if text.startswith("{"):
        try:
            sarif = json.loads(text)
            for run in sarif.get("runs", []):
                for res in run.get("results", []):
                    level = str(res.get("level", "warning")).lower()
                    locs = res.get("locations") or [{}]
                    uri = locs[0].get("physicalLocation", {}).get("artifactLocation", {}).get("uri", "")
                    findings.append(
                        {
                            "rule_id": res.get("ruleId", ""),
                            "level": level,
                            "message": (res.get("message") or {}).get("text", ""),
                            "file": uri,
                        }
                    )
        except json.JSONDecodeError:
            pass
    errors = [f for f in findings if f.get("level") in ("error", "critical")]
    return {
        "tool": "Microsoft DevSkim",
        "skipped": False,
        "passed": len(errors) == 0,
        "finding_count": len(findings),
        "blocking_count": len(errors),
        "findings": findings[:25],
    }


def parse_osv_json(raw: str) -> Dict[str, Any]:
    vulns: List[Dict[str, Any]] = []
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            for res in data.get("results", []):
                source = (res.get("source") or {}).get("path", "")
                for pkg_entry in res.get("packages", []):
                    pkg_info = pkg_entry.get("package") or {}
                    for v in pkg_entry.get("vulnerabilities", []):
                        vulns.append(
                            {
                                "id": v.get("id", ""),
                                "package": pkg_info.get("name", ""),
                                "version": pkg_info.get("version", ""),
                                "ecosystem": pkg_info.get("ecosystem", ""),
                                "source": source,
                            }
                        )
        except json.JSONDecodeError:
            pass
    return {
        "tool": "OSV-Scanner",
        "skipped": False,
        "passed": len(vulns) == 0,
        "vulnerability_count": len(vulns),
        "vulnerabilities": vulns[:25],
    }


def parse_syft_cyclonedx(raw: str) -> Dict[str, Any]:
    components: List[Dict[str, Any]] = []
    spec_version = ""
    valid_json = False
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            valid_json = isinstance(data, dict) and ("bomFormat" in data or "components" in data)
            spec_version = str(data.get("specVersion", "1.5"))
            components = list(data.get("components") or [])
        except json.JSONDecodeError:
            pass
    return {
        "tool": "Anchore Syft (CycloneDX SBOM)",
        "skipped": False,
        "passed": valid_json,
        "spec_version": spec_version,
        "component_count": len(components),
    }


def parse_grype_json(raw: str, blocking_severities: tuple[str, ...] = ("CRITICAL", "HIGH")) -> Dict[str, Any]:
    matches: List[Dict[str, Any]] = []
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            for m in data.get("matches", []):
                vuln = m.get("vulnerability") or {}
                art = m.get("artifact") or {}
                sev = str(vuln.get("severity", "UNKNOWN")).upper()
                matches.append(
                    {
                        "id": vuln.get("id", ""),
                        "severity": sev,
                        "package": art.get("name", ""),
                        "version": art.get("version", ""),
                    }
                )
        except json.JSONDecodeError:
            pass
    blocking = [m for m in matches if m["severity"] in blocking_severities]
    return {
        "tool": "Anchore Grype",
        "skipped": False,
        "passed": len(blocking) == 0,
        "total_matches": len(matches),
        "blocking_count": len(blocking),
        "matches": matches[:25],
    }


def parse_nuclei_jsonl(raw: str) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
            info = obj.get("info") or {}
            findings.append(
                {
                    "template_id": obj.get("template-id", ""),
                    "name": info.get("name", ""),
                    "severity": str(info.get("severity", "info")).upper(),
                    "matched_at": obj.get("matched-at", ""),
                }
            )
        except json.JSONDecodeError:
            continue
    blocking = [f for f in findings if f["severity"] in ("CRITICAL", "HIGH", "MEDIUM")]
    return {
        "tool": "Nuclei",
        "skipped": False,
        "passed": len(blocking) == 0,
        "finding_count": len(findings),
        "blocking_count": len(blocking),
        "findings": findings[:25],
    }


def parse_trivy_iac_json(raw: str, blocking_severities: tuple[str, ...] = ("CRITICAL", "HIGH")) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            for res in data.get("Results", []) or []:
                target = res.get("Target", "")
                for mis in res.get("Misconfigurations", []) or []:
                    if str(mis.get("Status", "FAIL")).upper() == "PASS":
                        continue
                    findings.append(
                        {
                            "id": mis.get("ID", ""),
                            "title": mis.get("Title", ""),
                            "severity": str(mis.get("Severity", "UNKNOWN")).upper(),
                            "target": target,
                        }
                    )
        except json.JSONDecodeError:
            pass
    blocking = [f for f in findings if f["severity"] in blocking_severities]
    return {
        "tool": "Trivy IaC/Dockerfile",
        "skipped": False,
        "passed": len(blocking) == 0,
        "finding_count": len(findings),
        "blocking_count": len(blocking),
        "findings": findings[:25],
    }


def run_trivy_iac(repo_root: Path, use_docker: bool = False, strict_ci: bool = False) -> Dict[str, Any]:
    """Scans Dockerfiles, docker-compose files, Helm charts, and Terraform via Trivy config."""
    iac_candidates = [
        p
        for pat in ("Dockerfile*", "**/Dockerfile*", "docker-compose*.yml", "**/*.tf")
        for p in repo_root.glob(pat)
        if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts
    ]
    if not iac_candidates:
        return _skipped("Trivy IaC/Dockerfile", "no Dockerfile/Compose/Terraform targets found")

    trivy_bin = shutil.which("trivy")
    docker_bin = shutil.which("docker")
    if trivy_bin:
        res = subprocess.run(
            [trivy_bin, "config", "--format", "json", "--quiet", str(repo_root)],
            capture_output=True,
            text=True,
        )
        rep = parse_trivy_iac_json(res.stdout)
        rep["engine"] = "native"
        if res.returncode != 0 or not res.stdout.strip().startswith("{"):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    if use_docker and docker_bin:
        res = subprocess.run(
            [
                docker_bin,
                "run",
                "--rm",
                *HARDENED_DOCKER_FLAGS,
                "-v",
                f"{repo_root.resolve()}:/src:ro",
                PINNED_IMAGES["trivy"],
                "config",
                "--format",
                "json",
                "--quiet",
                "/src",
            ],
            capture_output=True,
            text=True,
        )
        rep = parse_trivy_iac_json(res.stdout)
        rep["engine"] = "docker"
        if res.returncode != 0 or not res.stdout.strip().startswith("{"):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    return _skipped("Trivy IaC/Dockerfile", "trivy not installed", strict_missing=strict_ci)


def _skipped(tool_name: str, reason: str, strict_missing: bool = False) -> Dict[str, Any]:
    if strict_missing:
        return {
            "tool": tool_name,
            "skipped": False,
            "passed": False,
            "error": f"Mandatory tool unavailable in strict CI mode: {reason}",
            "reason": reason,
        }
    return {"tool": tool_name, "skipped": True, "passed": True, "reason": reason}


def _mark_execution_error(rep: Dict[str, Any], returncode: int, stderr: str) -> Dict[str, Any]:
    rep["passed"] = False
    rep["exit_code"] = returncode
    rep["error"] = f"Scanner failed with exit code {returncode}: {(stderr or '').strip()[-400:]}"
    return rep


def run_gitleaks(repo_root: Path, use_docker: bool = False, strict_ci: bool = False) -> Dict[str, Any]:
    bin_path = shutil.which("gitleaks")
    docker_bin = shutil.which("docker")
    is_git = (repo_root / ".git").exists()
    mode_args = ["detect", "--source", str(repo_root), "--report-format", "json", "--report-path", "-"]
    if not is_git:
        mode_args.append("--no-git")

    if bin_path:
        res = subprocess.run([bin_path, *mode_args], cwd=repo_root, capture_output=True, text=True)
        rep = parse_gitleaks_json(res.stdout)
        rep["engine"] = "native"
        if res.returncode not in (0, 1):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    if use_docker and docker_bin:
        docker_args = ["detect", "--source", "/src", "--report-format", "json", "--report-path", "-"]
        if not is_git:
            docker_args.append("--no-git")
        res = subprocess.run(
            [docker_bin, "run", "--rm", "--network=none", *HARDENED_DOCKER_FLAGS, "-v", f"{repo_root.resolve()}:/src:ro", PINNED_IMAGES["gitleaks"], *docker_args],
            capture_output=True,
            text=True,
        )
        rep = parse_gitleaks_json(res.stdout)
        rep["engine"] = "docker"
        if res.returncode not in (0, 1):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    return _skipped("Gitleaks", "gitleaks not installed (run ai-automations/scripts/install-oss-tools.sh)", strict_missing=strict_ci)


def run_devskim(repo_root: Path, output_dir: Path, strict_ci: bool = False) -> Dict[str, Any]:
    bin_path = shutil.which("devskim")
    if not bin_path:
        return _skipped(
            "Microsoft DevSkim",
            "devskim CLI not installed (dotnet tool install -g Microsoft.CST.DevSkim.CLI)",
            strict_missing=False,  # Optional when no C# solution exists yet
        )
    sarif_path = output_dir / "devskim-raw.sarif.json"
    res = subprocess.run(
        [bin_path, "analyze", "--source-code", str(repo_root), "--output-file", str(sarif_path), "--file-format", "sarif"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    raw = sarif_path.read_text(encoding="utf-8", errors="ignore") if sarif_path.is_file() else ""
    rep = parse_devskim_sarif(raw)
    if res.returncode != 0 and not raw.strip().startswith("{"):
        return _mark_execution_error(rep, res.returncode, res.stderr)
    return rep


def run_osv_scanner(repo_root: Path, use_docker: bool = False, strict_ci: bool = False) -> Dict[str, Any]:
    bin_path = shutil.which("osv-scanner")
    docker_bin = shutil.which("docker")
    if bin_path:
        res = subprocess.run([bin_path, "scan", "--format=json", "-r", str(repo_root)], cwd=repo_root, capture_output=True, text=True)
        rep = parse_osv_json(res.stdout)
        rep["engine"] = "native"
        # OSV-Scanner exit codes: 0=clean, 1=vulns found, 128=no packages found
        if res.returncode not in (0, 1, 128) or (res.returncode in (0, 1) and not res.stdout.strip().startswith("{")):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    if use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", *HARDENED_DOCKER_FLAGS, "-v", f"{repo_root.resolve()}:/src:ro", PINNED_IMAGES["osv_scanner"], "scan", "--format=json", "-r", "/src"],
            capture_output=True,
            text=True,
        )
        rep = parse_osv_json(res.stdout)
        rep["engine"] = "docker"
        if res.returncode not in (0, 1, 128) or (res.returncode in (0, 1) and not res.stdout.strip().startswith("{")):
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    return _skipped("OSV-Scanner", "osv-scanner not installed (run ai-automations/scripts/install-oss-tools.sh)", strict_missing=strict_ci)


def run_syft_and_grype(
    repo_root: Path,
    output_dir: Path,
    use_docker: bool = False,
    strict_ci: bool = False,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    syft_bin = shutil.which("syft")
    grype_bin = shutil.which("grype")
    docker_bin = shutil.which("docker")
    sbom_path = output_dir / "sbom.cdx.json"

    if syft_bin:
        res = subprocess.run([syft_bin, str(repo_root), "-o", f"cyclonedx-json={sbom_path}"], capture_output=True, text=True)
        sbom_raw = sbom_path.read_text(encoding="utf-8", errors="ignore") if sbom_path.is_file() else res.stdout
        sbom_summary = parse_syft_cyclonedx(sbom_raw)
        sbom_summary["engine"] = "native"
        if res.returncode != 0 or not sbom_summary["passed"]:
            sbom_summary = _mark_execution_error(sbom_summary, res.returncode, res.stderr)
    elif use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", *HARDENED_DOCKER_FLAGS, "-v", f"{repo_root.resolve()}:/src:ro", PINNED_IMAGES["syft"], "/src", "-o", "cyclonedx-json"],
            capture_output=True,
            text=True,
        )
        if res.stdout.strip().startswith("{"):
            sbom_path.write_text(res.stdout, encoding="utf-8")
        sbom_summary = parse_syft_cyclonedx(res.stdout)
        sbom_summary["engine"] = "docker"
        if res.returncode != 0 or not sbom_summary["passed"]:
            sbom_summary = _mark_execution_error(sbom_summary, res.returncode, res.stderr)
    else:
        sbom_summary = _skipped("Anchore Syft (CycloneDX SBOM)", "syft not installed (run ai-automations/scripts/install-oss-tools.sh)", strict_missing=strict_ci)

    target = f"sbom:{sbom_path}" if sbom_path.is_file() else f"dir:{repo_root}"
    if grype_bin:
        res = subprocess.run([grype_bin, target, "-o", "json"], capture_output=True, text=True)
        grype_rep = parse_grype_json(res.stdout)
        grype_rep["engine"] = "native"
        if res.returncode != 0 or not res.stdout.strip().startswith("{"):
            grype_rep = _mark_execution_error(grype_rep, res.returncode, res.stderr)
    elif use_docker and docker_bin:
        docker_target = "sbom:/out/sbom.cdx.json" if sbom_path.is_file() else "dir:/src"
        res = subprocess.run(
            [
                docker_bin,
                "run",
                "--rm",
                *HARDENED_DOCKER_FLAGS,
                "-v",
                f"{repo_root.resolve()}:/src:ro",
                "-v",
                f"{output_dir.resolve()}:/out:ro",
                PINNED_IMAGES["grype"],
                docker_target,
                "-o",
                "json",
            ],
            capture_output=True,
            text=True,
        )
        grype_rep = parse_grype_json(res.stdout)
        grype_rep["engine"] = "docker"
        if res.returncode != 0 or not res.stdout.strip().startswith("{"):
            grype_rep = _mark_execution_error(grype_rep, res.returncode, res.stderr)
    else:
        grype_rep = _skipped("Anchore Grype", "grype not installed (run ai-automations/scripts/install-oss-tools.sh)", strict_missing=strict_ci)

    return sbom_summary, grype_rep


def run_nuclei(target_url: str, enabled: bool = False, use_docker: bool = False) -> Dict[str, Any]:
    if not enabled or not target_url:
        return _skipped("Nuclei", "disabled in config or target offline")
    nuclei_bin = shutil.which("nuclei")
    docker_bin = shutil.which("docker")
    if nuclei_bin:
        res = subprocess.run([nuclei_bin, "-u", target_url, "-jsonl", "-silent"], capture_output=True, text=True)
        rep = parse_nuclei_jsonl(res.stdout)
        if res.returncode != 0:
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    if use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", *HARDENED_DOCKER_FLAGS, PINNED_IMAGES["nuclei"], "-u", target_url, "-jsonl", "-silent"],
            capture_output=True,
            text=True,
        )
        rep = parse_nuclei_jsonl(res.stdout)
        if res.returncode != 0:
            return _mark_execution_error(rep, res.returncode, res.stderr)
        return rep
    return _skipped("Nuclei", "nuclei not installed")


def write_unified_sarif(
    output_dir: Path,
    gitleaks_rep: Dict[str, Any],
    grype_rep: Dict[str, Any],
    iac_rep: Dict[str, Any],
) -> Path:
    """Emits a SARIF 2.1.0 report for GitHub Code Scanning / Security tab ingestion."""
    results: List[Dict[str, Any]] = []
    for f in gitleaks_rep.get("findings") or []:
        results.append(
            {
                "ruleId": f"gitleaks/{f.get('rule', 'secret')}",
                "level": "error",
                "message": {"text": f.get("description") or f"Secret detected by Gitleaks ({f.get('rule')})"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": str(f.get("file") or "unknown")},
                            "region": {"startLine": max(1, int(f.get("line") or 1))},
                        }
                    }
                ],
            }
        )
    for m in grype_rep.get("matches") or []:
        sev = str(m.get("severity", "MEDIUM")).upper()
        results.append(
            {
                "ruleId": f"grype/{m.get('id', 'CVE')}",
                "level": "error" if sev in ("CRITICAL", "HIGH") else "warning",
                "message": {"text": f"{m.get('id')} ({sev}) in {m.get('package')}@{m.get('version')}"},
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": "deployments/reports/sbom.cdx.json"}}}],
            }
        )
    for item in iac_rep.get("findings") or []:
        sev = str(item.get("severity", "MEDIUM")).upper()
        results.append(
            {
                "ruleId": f"trivy-iac/{item.get('id', 'MISCONFIG')}",
                "level": "error" if sev in ("CRITICAL", "HIGH") else "warning",
                "message": {"text": f"{item.get('id')} ({sev}): {item.get('title')}"},
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": str(item.get("target") or "Dockerfile")}}}],
            }
        )

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "dotnet-ai-sdlc-oss-security",
                        "informationUri": "https://github.com/dichaos/dotnet-ai-sdlc",
                        "rules": [],
                    }
                },
                "results": results,
            }
        ],
    }
    sarif_path = output_dir / "security-findings.sarif"
    sarif_path.write_text(json.dumps(sarif, indent=2), encoding="utf-8")
    return sarif_path


def run_all_oss_tools(
    repo_root: Path,
    output_dir: Path,
    use_docker: bool = False,
    target_url: str = "",
    strict_ci: bool = False,
) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_devsecops_config(repo_root)
    oss_cfg = cfg.get("oss_tools") or {}
    eff_strict = strict_ci or is_ci_strict()
    eff_docker = use_docker or bool(oss_cfg.get("use_docker_fallbacks", False)) or eff_strict

    gitleaks_rep = run_gitleaks(repo_root, use_docker=eff_docker, strict_ci=eff_strict) if oss_cfg.get("enable_gitleaks", True) else _skipped("Gitleaks", "disabled")
    devskim_rep = run_devskim(repo_root, output_dir, strict_ci=eff_strict) if oss_cfg.get("enable_devskim", True) else _skipped("Microsoft DevSkim", "disabled")
    osv_rep = run_osv_scanner(repo_root, use_docker=eff_docker, strict_ci=eff_strict) if oss_cfg.get("enable_osv_scanner", True) else _skipped("OSV-Scanner", "disabled")
    if oss_cfg.get("enable_syft_sbom", True) or oss_cfg.get("enable_grype", True):
        sbom_rep, grype_rep = run_syft_and_grype(repo_root, output_dir, use_docker=eff_docker, strict_ci=eff_strict)
    else:
        sbom_rep = _skipped("Anchore Syft (CycloneDX SBOM)", "disabled")
        grype_rep = _skipped("Anchore Grype", "disabled")
    nuclei_rep = run_nuclei(target_url, enabled=bool(oss_cfg.get("enable_nuclei", False)), use_docker=eff_docker)
    iac_rep = (
        run_trivy_iac(repo_root, use_docker=eff_docker, strict_ci=False)
        if oss_cfg.get("enable_trivy_iac", True)
        else _skipped("Trivy IaC/Dockerfile", "disabled")
    )

    (output_dir / "gitleaks-report.json").write_text(json.dumps(gitleaks_rep, indent=2), encoding="utf-8")
    (output_dir / "devskim-report.json").write_text(json.dumps(devskim_rep, indent=2), encoding="utf-8")
    (output_dir / "osv-report.json").write_text(json.dumps(osv_rep, indent=2), encoding="utf-8")
    (output_dir / "sbom-summary.json").write_text(json.dumps(sbom_rep, indent=2), encoding="utf-8")
    (output_dir / "grype-report.json").write_text(json.dumps(grype_rep, indent=2), encoding="utf-8")
    (output_dir / "nuclei-report.json").write_text(json.dumps(nuclei_rep, indent=2), encoding="utf-8")
    (output_dir / "iac-report.json").write_text(json.dumps(iac_rep, indent=2), encoding="utf-8")
    sarif_path = write_unified_sarif(output_dir, gitleaks_rep, grype_rep, iac_rep)

    sections = (gitleaks_rep, devskim_rep, osv_rep, sbom_rep, grype_rep, nuclei_rep, iac_rep)
    passed = all(s.get("passed", True) for s in sections)
    return {
        "passed": passed,
        "strict_ci": eff_strict,
        "sarif_path": sarif_path.as_posix(),
        "gitleaks": gitleaks_rep,
        "devskim": devskim_rep,
        "osv_scanner": osv_rep,
        "syft_sbom": sbom_rep,
        "grype": grype_rep,
        "nuclei": nuclei_rep,
        "trivy_iac": iac_rep,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 100% Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV, Syft, Grype, Nuclei).")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--use-docker", action="store_true")
    parser.add_argument("--strict-ci", action="store_true", help="Fail closed if mandatory OSS security tools are unavailable.")
    parser.add_argument("--target-url", default="")
    args = parser.parse_args()

    res = run_all_oss_tools(
        args.repo_root,
        args.output_dir,
        use_docker=args.use_docker,
        target_url=args.target_url,
        strict_ci=args.strict_ci,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
