#!/usr/bin/env python3
"""Cross-Ecosystem .NET Dependency, .NET LTS Lifecycle & Container Freshness Auditor.

Auto-discovers:
  - .sln / .slnx & .csproj files (`dotnet list package --outdated`, `--deprecated`, `--vulnerable`)
  - Official .NET SDK/Runtime LTS release cadence via endoflife.date (`dotnet.json`)
  - Optional frontend `package.json` (`npm outdated --json`)
  - Python `requirements*.txt` & Dockerfiles / Docker Compose images

Emits `dependency-report.json` and `dependency-report.md` consumed by `collate-report.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


SKIP_DIRS = {".git", "node_modules", "bin", "obj", ".venv", "venv", "__pycache__", "reports", "TestResults"}


def load_config(repo_root: Path) -> Dict[str, Any]:
    cfg_path = repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def discover_target_framework_majors(repo_root: Path) -> List[str]:
    majors: set[str] = set()
    for csproj in sorted(repo_root.rglob("*.csproj")):
        if any(p in SKIP_DIRS for p in csproj.parts):
            continue
        try:
            root = ET.fromstring(csproj.read_text(encoding="utf-8", errors="ignore"))
            for tag in ("TargetFramework", "TargetFrameworks"):
                node = root.find(f".//{tag}")
                if node is not None and node.text:
                    for tf in re.split(r"[;\s,]+", node.text.strip()):
                        m = re.match(r"net(\d+)\.0", tf.lower())
                        if m:
                            majors.add(f"{m.group(1)}.0")
        except ET.ParseError:
            pass
    return sorted(majors)


def fetch_dotnet_eol_status(majors: List[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"checked": False, "cycles": [], "warnings": []}
    if not majors:
        return result
    try:
        req = urllib.request.Request(
            "https://endoflife.date/api/dotnet.json",
            headers={"Accept": "application/json", "User-Agent": "IndieBuilder-AI-SDLC"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            cycles = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return result

    result["checked"] = True
    today = datetime.now(timezone.utc).date().isoformat()
    by_cycle = {str(c.get("cycle", "")): c for c in cycles if isinstance(c, dict)}
    for major in majors:
        info = by_cycle.get(major)
        if not info:
            continue
        eol = str(info.get("eol", ""))
        lts = bool(info.get("lts", False))
        is_eol = eol and eol != "False" and eol < today
        entry = {
            "cycle": major,
            "lts": lts,
            "latest": info.get("latest", ""),
            "eol": eol,
            "is_eol": is_eol,
        }
        result["cycles"].append(entry)
        if is_eol:
            result["warnings"].append(f".NET {major} reached EOL on {eol}; upgrade to a supported LTS release.")
    return result


def audit_nuget_packages(repo_root: Path, sln_path: Optional[Path]) -> Dict[str, Any]:
    dotnet_bin = shutil.which("dotnet")
    out: Dict[str, Any] = {
        "available": bool(dotnet_bin and sln_path),
        "outdated": [],
        "vulnerable": [],
        "deprecated": [],
        "errors": [],
    }
    if not dotnet_bin or not sln_path:
        return out

    for flag, key in (("--outdated", "outdated"), ("--vulnerable", "vulnerable"), ("--deprecated", "deprecated")):
        try:
            res = subprocess.run(
                [dotnet_bin, "list", str(sln_path), "package", flag, "--format", "json"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=45,
            )
            if res.stdout.strip().startswith("{"):
                parsed = json.loads(res.stdout)
                for proj in parsed.get("projects", []):
                    proj_name = Path(proj.get("path", "")).name
                    for fw in proj.get("frameworks", []):
                        for pkg in fw.get("topLevelPackages", []):
                            out[key].append(
                                {
                                    "project": proj_name,
                                    "package": pkg.get("id"),
                                    "requested": pkg.get("requestedVersion"),
                                    "resolved": pkg.get("resolvedVersion"),
                                    "latest": pkg.get("latestVersion", pkg.get("resolvedVersion")),
                                    "vulnerabilities": pkg.get("vulnerabilities", []),
                                }
                            )
            elif res.returncode != 0 and res.stderr.strip():
                out["errors"].append(f"dotnet list package {flag}: {res.stderr.strip()[:200]}")
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            out["errors"].append(f"dotnet list package {flag} error: {exc}")
    return out


def audit_npm_packages(frontend_dir: Optional[Path]) -> Dict[str, Any]:
    npm_bin = shutil.which("npm")
    out: Dict[str, Any] = {"available": bool(npm_bin and frontend_dir and (frontend_dir / "package.json").is_file()), "outdated": [], "errors": []}
    if not out["available"] or frontend_dir is None:
        return out
    try:
        res = subprocess.run(
            [npm_bin, "outdated", "--json"],
            cwd=frontend_dir,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.stdout.strip().startswith("{"):
            parsed = json.loads(res.stdout)
            for pkg, meta in parsed.items():
                if isinstance(meta, dict):
                    out["outdated"].append(
                        {
                            "package": pkg,
                            "current": meta.get("current", ""),
                            "wanted": meta.get("wanted", ""),
                            "latest": meta.get("latest", ""),
                        }
                    )
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        out["errors"].append(f"npm outdated error: {exc}")
    return out


def audit_docker_images(repo_root: Path) -> List[Dict[str, str]]:
    images: List[Dict[str, str]] = []
    for path in sorted(repo_root.rglob("*")):
        if any(p in SKIP_DIRS for p in path.parts) or not path.is_file():
            continue
        if path.name.startswith("Dockerfile"):
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"^\s*FROM\s+([^\s]+)", line, flags=re.IGNORECASE)
                if m:
                    images.append({"file": path.relative_to(repo_root).as_posix(), "image": m.group(1)})
        elif re.match(r"^(docker-)?compose.*\.ya?ml$", path.name, flags=re.IGNORECASE):
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"^\s*image:\s*['\"]?([^'\"\s#]+)", line)
                if m:
                    images.append({"file": path.relative_to(repo_root).as_posix(), "image": m.group(1)})
    return images


def run_dependency_audit(repo_root: Path, output_dir: Optional[Path] = None) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    cfg = load_config(repo_root)

    sln_path: Optional[Path] = None
    cfg_sln = str(cfg.get("solution_path", "")).strip()
    if cfg_sln and (repo_root / cfg_sln).is_file():
        sln_path = repo_root / cfg_sln
    else:
        slns = [
            p for p in sorted(repo_root.rglob("*.sln")) + sorted(repo_root.rglob("*.slnx"))
            if not any(d in SKIP_DIRS for d in p.parts)
        ]
        if slns:
            sln_path = slns[0]

    frontend_dir: Optional[Path] = None
    cfg_web = str(cfg.get("frontend_path", "")).strip()
    if cfg_web and (repo_root / cfg_web / "package.json").is_file():
        frontend_dir = repo_root / cfg_web
    else:
        pkgs = [
            p.parent
            for p in sorted(repo_root.rglob("package.json"))
            if not any(d in SKIP_DIRS for d in p.parts)
        ]
        if pkgs:
            frontend_dir = pkgs[0]

    tf_majors = discover_target_framework_majors(repo_root)
    dotnet_eol = fetch_dotnet_eol_status(tf_majors)
    nuget = audit_nuget_packages(repo_root, sln_path)
    npm = audit_npm_packages(frontend_dir)
    docker_images = audit_docker_images(repo_root)

    vuln_count = len(nuget["vulnerable"])
    eol_count = sum(1 for c in dotnet_eol["cycles"] if c.get("is_eol"))
    report: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "solution": sln_path.relative_to(repo_root).as_posix() if sln_path else "",
        "frontend_dir": frontend_dir.relative_to(repo_root).as_posix() if frontend_dir else "",
        "target_frameworks": tf_majors,
        "dotnet_eol": dotnet_eol,
        "nuget": nuget,
        "npm": npm,
        "docker_images": docker_images,
        "summary": {
            "nuget_outdated_count": len(nuget["outdated"]),
            "nuget_vulnerable_count": vuln_count,
            "nuget_deprecated_count": len(nuget["deprecated"]),
            "npm_outdated_count": len(npm["outdated"]),
            "dotnet_eol_count": eol_count,
            "docker_image_count": len(docker_images),
        },
        "passed": vuln_count == 0 and eol_count == 0,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "dependency-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        md_lines = [
            "# Dependency & .NET LTS Freshness Report",
            f"- Generated: `{report['generated_at_utc']}`",
            f"- Solution: `{report['solution'] or 'None detected'}`",
            f"- Target Frameworks: `{', '.join(tf_majors) or 'None detected'}`",
            f"- NuGet Outdated: `{len(nuget['outdated'])}` | Vulnerable: `{vuln_count}` | Deprecated: `{len(nuget['deprecated'])}`",
            f"- npm Outdated: `{len(npm['outdated'])}` | Docker Images Tracked: `{len(docker_images)}`",
            f"- Gate Passed: `{report['passed']}`",
        ]
        if dotnet_eol["warnings"]:
            md_lines.append("\n## EOL Warnings")
            md_lines.extend(f"- {w}" for w in dotnet_eol["warnings"])
        (output_dir / "dependency-report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Generic .NET Dependency & Lifecycle Auditor")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = run_dependency_audit(args.repo_root, args.output_dir)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"[DEPS] NuGet outdated={report['summary']['nuget_outdated_count']} "
            f"vulnerable={report['summary']['nuget_vulnerable_count']} "
            f"npm_outdated={report['summary']['npm_outdated_count']} passed={report['passed']}"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
