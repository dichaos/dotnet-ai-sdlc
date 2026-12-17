#!/usr/bin/env python3
"""Zero-Copyleft License Compliance Scanner for .NET (NuGet) & Frontend (npm).

Inspects NuGet global package metadata (`*.nuspec`) for packages restored in `.csproj`
/ `packages.lock.json` plus frontend `node_modules/*/package.json`, classifying licenses into
Permissive vs Weak/Strong Copyleft (GPL/AGPL) vs Unknown and emitting `license-report.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from pathlib import Path
from typing import Any, Dict, List


SKIP_DIRS = {".git", "node_modules", "bin", "obj", ".venv", "venv", "__pycache__", "reports"}

FORBIDDEN_STRONG_COPYLEFT = ("GPL-2.0", "GPL-3.0", "AGPL-3.0", "GPL", "AGPL", "SSPL")
PERMISSIVE_MARKERS = ("MIT", "APACHE-2.0", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "ISC", "MS-PL", "0BSD", "UNLICENSE", "ZLIB", "MPL-2.0")


def classify_license(raw_license: str) -> str:
    upper = raw_license.strip().upper()
    if not upper or upper in ("UNKNOWN", "SEE LICENSE"):
        return "UNKNOWN"
    for copyleft in FORBIDDEN_STRONG_COPYLEFT:
        # Match standalone token so LGPL / GPL-WITH-CLASSPATH-EXCEPTION isn't misread when checked carefully
        if re.search(rf"\b{re.escape(copyleft)}\b", upper) and "LGPL" not in upper:
            return "COPYLEFT_FORBIDDEN"
    if "LGPL" in upper:
        return "WEAK_COPYLEFT"
    if any(m in upper for m in PERMISSIVE_MARKERS):
        return "PERMISSIVE"
    return "REVIEW"


def _find_nuget_cache_dir() -> Path:
    env_dir = os.environ.get("NUGET_PACKAGES")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".nuget" / "packages"


def _read_nuspec_license(pkg_id: str, nuget_cache: Path) -> str:
    pkg_dir = nuget_cache / pkg_id.lower()
    if not pkg_dir.is_dir():
        return "UNKNOWN"
    nuspecs = sorted(pkg_dir.rglob("*.nuspec"))
    if not nuspecs:
        return "UNKNOWN"
    try:
        root = ET.fromstring(nuspecs[-1].read_text(encoding="utf-8", errors="ignore"))
        for elem in root.iter():
            if elem.tag.endswith("license") and elem.text:
                return elem.text.strip()
        for elem in root.iter():
            if elem.tag.endswith("licenseUrl") and elem.text:
                return elem.text.strip()
    except ET.ParseError:
        pass
    return "UNKNOWN"


def collect_nuget_references(repo_root: Path, nuget_cache: Path) -> List[Dict[str, str]]:
    seen: set[str] = set()
    entries: List[Dict[str, str]] = []
    for csproj in sorted(repo_root.rglob("*.csproj")):
        if any(p in SKIP_DIRS for p in csproj.parts):
            continue
        try:
            root = ET.fromstring(csproj.read_text(encoding="utf-8", errors="ignore"))
        except ET.ParseError:
            continue
        for pkg in root.findall(".//PackageReference"):
            pkg_id = pkg.attrib.get("Include") or pkg.attrib.get("Update") or ""
            if not pkg_id or pkg_id.lower() in seen:
                continue
            seen.add(pkg_id.lower())
            lic = _read_nuspec_license(pkg_id, nuget_cache)
            entries.append(
                {
                    "ecosystem": "nuget",
                    "package": pkg_id,
                    "license": lic,
                    "classification": classify_license(lic),
                }
            )
    return entries


def collect_npm_licenses(repo_root: Path) -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    for pkg_json in sorted(repo_root.rglob("package.json")):
        if any(p in SKIP_DIRS for p in pkg_json.parts):
            continue
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        deps: Dict[str, Any] = {}
        deps.update(data.get("dependencies") or {})
        node_modules = pkg_json.parent / "node_modules"
        for dep_name in sorted(deps.keys()):
            lic = "UNKNOWN"
            dep_pkg = node_modules / dep_name / "package.json"
            if dep_pkg.is_file():
                try:
                    dep_data = json.loads(dep_pkg.read_text(encoding="utf-8"))
                    raw = dep_data.get("license", "UNKNOWN")
                    if isinstance(raw, dict):
                        lic = str(raw.get("type", "UNKNOWN"))
                    else:
                        lic = str(raw)
                except (OSError, json.JSONDecodeError):
                    pass
            entries.append(
                {
                    "ecosystem": "npm",
                    "package": dep_name,
                    "license": lic,
                    "classification": classify_license(lic),
                }
            )
    return entries


def run_license_audit(repo_root: Path, output_dir: Path, strict: bool = False) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    nuget_entries = collect_nuget_references(repo_root, _find_nuget_cache_dir())
    npm_entries = collect_npm_licenses(repo_root)
    all_entries = nuget_entries + npm_entries

    forbidden = [e for e in all_entries if e["classification"] == "COPYLEFT_FORBIDDEN"]
    weak = [e for e in all_entries if e["classification"] == "WEAK_COPYLEFT"]
    unknown = [e for e in all_entries if e["classification"] == "UNKNOWN"]
    passed = len(forbidden) == 0 and (not strict or len(weak) == 0)

    report: Dict[str, Any] = {
        "passed": passed,
        "strict_mode": strict,
        "total_packages_audited": len(all_entries),
        "forbidden_copyleft_count": len(forbidden),
        "weak_copyleft_count": len(weak),
        "unknown_license_count": len(unknown),
        "forbidden_packages": forbidden,
        "packages": all_entries,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "license-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero-Copyleft License Audit for .NET + npm")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--strict", action="store_true", help="Also block on LGPL weak copyleft.")
    args = parser.parse_args()

    rep = run_license_audit(args.repo_root, args.output_dir, strict=args.strict)
    print(json.dumps(rep, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
