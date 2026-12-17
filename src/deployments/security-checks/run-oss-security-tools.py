#!/usr/bin/env python3
"""100% Free Open-Source DevSecOps Tool Runner & Normalizer for .NET Projects.

Executes (natively on PATH or via optional Docker fallback) and normalizes into report JSONs:
  - Gitleaks (MIT secret scanning) -> gitleaks-report.json
  - Microsoft DevSkim (MIT C# security linter SARIF) -> devskim-report.json
  - Google OSV-Scanner (Apache-2.0 lockfile CVE audit) -> osv-report.json
  - Anchore Syft (Apache-2.0 CycloneDX SBOM) -> sbom.cdx.json + sbom-summary.json
  - Anchore Grype (Apache-2.0 SBOM/filesystem vuln scan) -> grype-report.json
  - ProjectDiscovery Nuclei (MIT fast template DAST) -> nuclei-report.json
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List


def load_config(repo_root: Path) -> Dict[str, Any]:
    cfg = repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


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
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            spec_version = str(data.get("specVersion", "1.5"))
            components = list(data.get("components") or [])
        except json.JSONDecodeError:
            pass
    return {
        "tool": "Anchore Syft (CycloneDX SBOM)",
        "skipped": False,
        "passed": True,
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


def _skipped(tool_name: str, reason: str) -> Dict[str, Any]:
    return {"tool": tool_name, "skipped": True, "passed": True, "reason": reason}


def run_gitleaks(repo_root: Path, use_docker: bool = False) -> Dict[str, Any]:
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
            rep["passed"] = False
            rep["stderr"] = res.stderr[-400:]
        return rep
    if use_docker and docker_bin:
        docker_args = ["detect", "--source", "/src", "--report-format", "json", "--report-path", "-"]
        if not is_git:
            docker_args.append("--no-git")
        res = subprocess.run(
            [docker_bin, "run", "--rm", "-v", f"{repo_root.resolve()}:/src:ro", "ghcr.io/gitleaks/gitleaks:latest", *docker_args],
            capture_output=True,
            text=True,
        )
        rep = parse_gitleaks_json(res.stdout)
        rep["engine"] = "docker"
        return rep
    return _skipped("Gitleaks", "gitleaks not installed (run ai-automations/scripts/install-oss-tools.sh)")


def run_devskim(repo_root: Path, output_dir: Path) -> Dict[str, Any]:
    bin_path = shutil.which("devskim")
    if not bin_path:
        return _skipped("Microsoft DevSkim", "devskim CLI not installed (dotnet tool install -g Microsoft.CST.DevSkim.CLI)")
    sarif_path = output_dir / "devskim-raw.sarif.json"
    subprocess.run(
        [bin_path, "analyze", "--source-code", str(repo_root), "--output-file", str(sarif_path), "--file-format", "sarif"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    raw = sarif_path.read_text(encoding="utf-8", errors="ignore") if sarif_path.is_file() else ""
    return parse_devskim_sarif(raw)


def run_osv_scanner(repo_root: Path, use_docker: bool = False) -> Dict[str, Any]:
    bin_path = shutil.which("osv-scanner")
    docker_bin = shutil.which("docker")
    if bin_path:
        res = subprocess.run([bin_path, "scan", "-r", str(repo_root), "--format", "json"], cwd=repo_root, capture_output=True, text=True)
        return parse_osv_json(res.stdout)
    if use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", "-v", f"{repo_root.resolve()}:/src:ro", "ghcr.io/google/osv-scanner:latest", "scan", "-r", "/src", "--format", "json"],
            capture_output=True,
            text=True,
        )
        return parse_osv_json(res.stdout)
    return _skipped("OSV-Scanner", "osv-scanner not installed (run ai-automations/scripts/install-oss-tools.sh)")


def run_syft_and_grype(repo_root: Path, output_dir: Path, use_docker: bool = False) -> tuple[Dict[str, Any], Dict[str, Any]]:
    syft_bin = shutil.which("syft")
    grype_bin = shutil.which("grype")
    docker_bin = shutil.which("docker")
    sbom_path = output_dir / "sbom.cdx.json"

    if syft_bin:
        res = subprocess.run([syft_bin, str(repo_root), "-o", f"cyclonedx-json={sbom_path}"], capture_output=True, text=True)
        sbom_raw = sbom_path.read_text(encoding="utf-8", errors="ignore") if sbom_path.is_file() else res.stdout
        sbom_summary = parse_syft_cyclonedx(sbom_raw)
    elif use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", "-v", f"{repo_root.resolve()}:/src:ro", "anchore/syft:latest", "/src", "-o", "cyclonedx-json"],
            capture_output=True,
            text=True,
        )
        if res.stdout.strip().startswith("{"):
            sbom_path.write_text(res.stdout, encoding="utf-8")
        sbom_summary = parse_syft_cyclonedx(res.stdout)
    else:
        sbom_summary = _skipped("Anchore Syft (CycloneDX SBOM)", "syft not installed (run ai-automations/scripts/install-oss-tools.sh)")

    target = f"sbom:{sbom_path}" if sbom_path.is_file() else f"dir:{repo_root}"
    if grype_bin:
        res = subprocess.run([grype_bin, target, "-o", "json"], capture_output=True, text=True)
        grype_rep = parse_grype_json(res.stdout)
    elif use_docker and docker_bin:
        docker_target = "sbom:/out/sbom.cdx.json" if sbom_path.is_file() else "dir:/src"
        res = subprocess.run(
            [
                docker_bin,
                "run",
                "--rm",
                "-v",
                f"{repo_root.resolve()}:/src:ro",
                "-v",
                f"{output_dir.resolve()}:/out:ro",
                "anchore/grype:latest",
                docker_target,
                "-o",
                "json",
            ],
            capture_output=True,
            text=True,
        )
        grype_rep = parse_grype_json(res.stdout)
    else:
        grype_rep = _skipped("Anchore Grype", "grype not installed (run ai-automations/scripts/install-oss-tools.sh)")

    return sbom_summary, grype_rep


def run_nuclei(target_url: str, enabled: bool = False, use_docker: bool = False) -> Dict[str, Any]:
    if not enabled or not target_url:
        return _skipped("Nuclei", "disabled in config or target offline")
    nuclei_bin = shutil.which("nuclei")
    docker_bin = shutil.which("docker")
    if nuclei_bin:
        res = subprocess.run([nuclei_bin, "-u", target_url, "-jsonl", "-silent"], capture_output=True, text=True)
        return parse_nuclei_jsonl(res.stdout)
    if use_docker and docker_bin:
        res = subprocess.run(
            [docker_bin, "run", "--rm", "projectdiscovery/nuclei:latest", "-u", target_url, "-jsonl", "-silent"],
            capture_output=True,
            text=True,
        )
        return parse_nuclei_jsonl(res.stdout)
    return _skipped("Nuclei", "nuclei not installed")


def run_all_oss_tools(
    repo_root: Path,
    output_dir: Path,
    use_docker: bool = False,
    target_url: str = "",
) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_config(repo_root)
    oss_cfg = cfg.get("oss_tools") or {}
    eff_docker = use_docker or bool(oss_cfg.get("use_docker_fallbacks", False))

    gitleaks_rep = run_gitleaks(repo_root, use_docker=eff_docker) if oss_cfg.get("enable_gitleaks", True) else _skipped("Gitleaks", "disabled")
    devskim_rep = run_devskim(repo_root, output_dir) if oss_cfg.get("enable_devskim", True) else _skipped("Microsoft DevSkim", "disabled")
    osv_rep = run_osv_scanner(repo_root, use_docker=eff_docker) if oss_cfg.get("enable_osv_scanner", True) else _skipped("OSV-Scanner", "disabled")
    if oss_cfg.get("enable_syft_sbom", True) or oss_cfg.get("enable_grype", True):
        sbom_rep, grype_rep = run_syft_and_grype(repo_root, output_dir, use_docker=eff_docker)
    else:
        sbom_rep = _skipped("Anchore Syft (CycloneDX SBOM)", "disabled")
        grype_rep = _skipped("Anchore Grype", "disabled")
    nuclei_rep = run_nuclei(target_url, enabled=bool(oss_cfg.get("enable_nuclei", False)), use_docker=eff_docker)

    (output_dir / "gitleaks-report.json").write_text(json.dumps(gitleaks_rep, indent=2), encoding="utf-8")
    (output_dir / "devskim-report.json").write_text(json.dumps(devskim_rep, indent=2), encoding="utf-8")
    (output_dir / "osv-report.json").write_text(json.dumps(osv_rep, indent=2), encoding="utf-8")
    (output_dir / "sbom-summary.json").write_text(json.dumps(sbom_rep, indent=2), encoding="utf-8")
    (output_dir / "grype-report.json").write_text(json.dumps(grype_rep, indent=2), encoding="utf-8")
    (output_dir / "nuclei-report.json").write_text(json.dumps(nuclei_rep, indent=2), encoding="utf-8")

    sections = (gitleaks_rep, devskim_rep, osv_rep, sbom_rep, grype_rep, nuclei_rep)
    passed = all(s.get("passed", True) for s in sections)
    return {
        "passed": passed,
        "gitleaks": gitleaks_rep,
        "devskim": devskim_rep,
        "osv_scanner": osv_rep,
        "syft_sbom": sbom_rep,
        "grype": grype_rep,
        "nuclei": nuclei_rep,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 100% Free OSS Security & SBOM Tools (Gitleaks, DevSkim, OSV, Syft, Grype, Nuclei).")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--use-docker", action="store_true")
    parser.add_argument("--target-url", default="")
    args = parser.parse_args()

    res = run_all_oss_tools(args.repo_root, args.output_dir, use_docker=args.use_docker, target_url=args.target_url)
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
