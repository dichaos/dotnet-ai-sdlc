#!/usr/bin/env python3
"""Zero-Copyleft Transitive License Compliance Scanner for .NET (NuGet), npm, and CycloneDX SBOMs.

Audits FULL transitive graphs cleanly by inspecting:
  1. Generated CycloneDX SBOM (`<output_dir>/sbom.cdx.json`) if present (Syft resolved transitive graph)
  2. Restored `.NET` transitive graphs (`obj/project.assets.json` & `packages.lock.json`) matched to exact
     `~/.nuget/packages/<id>/<version>/*.nuspec` versions (fallback to direct `.csproj` if unrestored)
  3. Transitive npm lockfiles (`package-lock.json` v2/v3 `packages` map) and `node_modules/*/package.json`

Honors `license_policy` in `ai-automations/rules/devsecops.config.json` (`strict`, `allow_copyleft`,
`fail_on_unknown`) as well as CLI `--strict`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from pathlib import Path
from typing import Any, Dict, List, Optional

ORCH_DIR = Path(__file__).resolve().parents[2] / "ai-automations" / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import SKIP_DIRS, load_devsecops_config, read_json_file  # noqa: E402

FORBIDDEN_STRONG_COPYLEFT = ("GPL-2.0", "GPL-3.0", "AGPL-3.0", "GPL", "AGPL", "SSPL")
PERMISSIVE_MARKERS = (
    "MIT",
    "APACHE-2.0",
    "BSD-2-CLAUSE",
    "BSD-3-CLAUSE",
    "ISC",
    "MS-PL",
    "0BSD",
    "UNLICENSE",
    "ZLIB",
    "MPL-2.0",
    "PSF-2.0",
)


def classify_license(raw_license: str) -> str:
    upper = raw_license.strip().upper()
    if not upper or upper in ("UNKNOWN", "SEE LICENSE", "NONE"):
        return "UNKNOWN"
    for copyleft in FORBIDDEN_STRONG_COPYLEFT:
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


def _read_nuspec_license(pkg_id: str, nuget_cache: Path, version: str = "") -> str:
    pkg_dir = nuget_cache / pkg_id.lower()
    if not pkg_dir.is_dir():
        return "UNKNOWN"

    candidates: List[Path] = []
    if version:
        exact_dir = pkg_dir / version.lower()
        if exact_dir.is_dir():
            candidates = sorted(exact_dir.glob("*.nuspec"))
    if not candidates:
        candidates = sorted(pkg_dir.rglob("*.nuspec"))
    if not candidates:
        return "UNKNOWN"

    try:
        root = ET.fromstring(candidates[-1].read_text(encoding="utf-8", errors="ignore"))
        for elem in root.iter():
            if elem.tag.endswith("license") and elem.text:
                return elem.text.strip()
        for elem in root.iter():
            if elem.tag.endswith("licenseUrl") and elem.text:
                return elem.text.strip()
    except ET.ParseError:
        pass
    return "UNKNOWN"


def collect_sbom_licenses(sbom_path: Path) -> List[Dict[str, str]]:
    """Extracts transitive package licenses from a Syft CycloneDX SBOM JSON file."""
    data = read_json_file(sbom_path)
    if not data:
        return []
    entries: List[Dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for comp in data.get("components") or []:
        if not isinstance(comp, dict):
            continue
        name = str(comp.get("name", "")).strip()
        version = str(comp.get("version", "")).strip()
        if not name:
            continue
        purl = str(comp.get("purl", ""))
        eco = purl.split(":")[1].split("/")[0] if purl.startswith("pkg:") and "/" in purl else "sbom"
        key = (eco.lower(), f"{name.lower()}@{version.lower()}")
        if key in seen:
            continue
        seen.add(key)

        lic_ids: List[str] = []
        for litem in comp.get("licenses") or []:
            if not isinstance(litem, dict):
                continue
            if "expression" in litem and litem["expression"]:
                lic_ids.append(str(litem["expression"]))
            elif isinstance(litem.get("license"), dict):
                lic_obj = litem["license"]
                val = lic_obj.get("id") or lic_obj.get("name") or ""
                if val:
                    lic_ids.append(str(val))
        lic = " OR ".join(lic_ids) if lic_ids else "UNKNOWN"
        entries.append(
            {
                "ecosystem": eco,
                "package": name,
                "version": version,
                "source": "sbom",
                "license": lic,
                "classification": classify_license(lic),
            }
        )
    return entries


def collect_nuget_references(repo_root: Path, nuget_cache: Path) -> List[Dict[str, str]]:
    """Audits full transitive NuGet graph via project.assets.json / packages.lock.json, falling back to .csproj."""
    seen: set[tuple[str, str]] = set()
    entries: List[Dict[str, str]] = []

    def add_pkg(pkg_id: str, version: str, source: str) -> None:
        key = (pkg_id.lower(), version.lower())
        if not pkg_id or key in seen:
            return
        seen.add(key)
        lic = _read_nuspec_license(pkg_id, nuget_cache, version=version)
        entries.append(
            {
                "ecosystem": "nuget",
                "package": pkg_id,
                "version": version,
                "source": source,
                "license": lic,
                "classification": classify_license(lic),
            }
        )

    # 1. Full transitive graph from obj/project.assets.json
    for assets_file in sorted(repo_root.rglob("project.assets.json")):
        if any(p in (".git", "node_modules", ".venv", "venv") for p in assets_file.parts):
            continue
        data = read_json_file(assets_file)
        for lib_key, lib_info in (data.get("libraries") or {}).items():
            if not isinstance(lib_info, dict) or lib_info.get("type") != "package":
                continue
            if "/" in lib_key:
                pid, ver = lib_key.split("/", 1)
                add_pkg(pid, ver, "project.assets.json")

    # 2. Full transitive graph from packages.lock.json
    for lock_file in sorted(repo_root.rglob("packages.lock.json")):
        if any(p in SKIP_DIRS for p in lock_file.parts):
            continue
        data = read_json_file(lock_file)
        for fw_deps in (data.get("dependencies") or {}).values():
            if not isinstance(fw_deps, dict):
                continue
            for pid, meta in fw_deps.items():
                if not isinstance(meta, dict):
                    continue
                if meta.get("type") == "Project":
                    continue
                ver = str(meta.get("resolved", meta.get("requested", "")))
                add_pkg(pid, ver, "packages.lock.json")

    # 3. Direct PackageReference fallback (for unrestored repos)
    seen_ids = {k[0] for k in seen}
    for csproj in sorted(repo_root.rglob("*.csproj")):
        if any(p in SKIP_DIRS for p in csproj.parts):
            continue
        try:
            root = ET.fromstring(csproj.read_text(encoding="utf-8", errors="ignore"))
        except ET.ParseError:
            continue
        for pkg in root.findall(".//PackageReference"):
            pkg_id = pkg.attrib.get("Include") or pkg.attrib.get("Update") or ""
            ver = pkg.attrib.get("Version") or ""
            if not pkg_id or pkg_id.lower() in seen_ids:
                continue
            seen_ids.add(pkg_id.lower())
            add_pkg(pkg_id, ver, csproj.name)

    return entries


def collect_npm_licenses(repo_root: Path) -> List[Dict[str, str]]:
    """Audits transitive npm dependencies via package-lock.json and node_modules/*/package.json."""
    entries: List[Dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add_npm(name: str, version: str, lic: str, source: str) -> None:
        key = (name.lower(), version.lower())
        if not name or key in seen:
            return
        seen.add(key)
        entries.append(
            {
                "ecosystem": "npm",
                "package": name,
                "version": version,
                "source": source,
                "license": lic,
                "classification": classify_license(lic),
            }
        )

    for pkg_json in sorted(repo_root.rglob("package.json")):
        if any(p in SKIP_DIRS for p in pkg_json.parts):
            continue
        pkg_dir = pkg_json.parent
        lock_file = pkg_dir / "package-lock.json"
        if lock_file.is_file():
            lock_data = read_json_file(lock_file)
            for mod_path, meta in (lock_data.get("packages") or {}).items():
                if not mod_path or not isinstance(meta, dict) or meta.get("dev"):
                    continue
                dep_name = mod_path.split("node_modules/")[-1]
                ver = str(meta.get("version", ""))
                lic = str(meta.get("license", "")).strip()
                if not lic:
                    dep_pkg = pkg_dir / mod_path / "package.json"
                    dep_data = read_json_file(dep_pkg)
                    raw = dep_data.get("license", "UNKNOWN")
                    lic = str(raw.get("type", "UNKNOWN")) if isinstance(raw, dict) else str(raw)
                add_npm(dep_name, ver, lic or "UNKNOWN", "package-lock.json")
            continue

        data = read_json_file(pkg_json)
        deps = data.get("dependencies") or {}
        node_modules = pkg_dir / "node_modules"
        for dep_name in sorted(deps.keys()):
            lic = "UNKNOWN"
            ver = str(deps.get(dep_name, ""))
            dep_pkg = node_modules / dep_name / "package.json"
            if dep_pkg.is_file():
                dep_data = read_json_file(dep_pkg)
                raw = dep_data.get("license", "UNKNOWN")
                lic = str(raw.get("type", "UNKNOWN")) if isinstance(raw, dict) else str(raw)
                ver = str(dep_data.get("version", ver))
            add_npm(dep_name, ver, lic, "package.json")

    return entries


def run_license_audit(
    repo_root: Path,
    output_dir: Path,
    strict: Optional[bool] = None,
    sbom_path: Optional[Path] = None,
) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    cfg = load_devsecops_config(repo_root=repo_root)
    lic_policy = cfg.get("license_policy") or {}
    eff_strict = bool(lic_policy.get("strict", False)) if strict is None else strict
    allow_copyleft = bool(lic_policy.get("allow_copyleft", False))
    fail_on_unknown = bool(lic_policy.get("fail_on_unknown", False))

    nuget_entries = collect_nuget_references(repo_root, _find_nuget_cache_dir())
    npm_entries = collect_npm_licenses(repo_root)

    eff_sbom = sbom_path or (output_dir / "sbom.cdx.json")
    sbom_entries = collect_sbom_licenses(eff_sbom) if eff_sbom.is_file() else []

    # Merge without duplicating exact (ecosystem, package, version)
    merged: List[Dict[str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for item in nuget_entries + npm_entries + sbom_entries:
        k = (item["ecosystem"].lower(), item["package"].lower(), item.get("version", "").lower())
        if k not in seen_keys:
            seen_keys.add(k)
            merged.append(item)

    forbidden = [e for e in merged if e["classification"] == "COPYLEFT_FORBIDDEN"]
    weak = [e for e in merged if e["classification"] == "WEAK_COPYLEFT"]
    unknown = [e for e in merged if e["classification"] == "UNKNOWN"]

    passed = (
        (allow_copyleft or len(forbidden) == 0)
        and (not eff_strict or len(weak) == 0)
        and (not fail_on_unknown or len(unknown) == 0)
    )

    report: Dict[str, Any] = {
        "passed": passed,
        "strict_mode": eff_strict,
        "fail_on_unknown": fail_on_unknown,
        "sbom_used": eff_sbom.is_file(),
        "transitive_sources_used": sorted({e.get("source", "") for e in merged if e.get("source")}),
        "total_packages_audited": len(merged),
        "forbidden_copyleft_count": len(forbidden),
        "weak_copyleft_count": len(weak),
        "unknown_license_count": len(unknown),
        "forbidden_packages": forbidden,
        "packages": merged,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "license-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero-Copyleft Transitive License Audit for .NET, npm, and CycloneDX SBOM")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--sbom", type=Path, default=None, help="Optional CycloneDX SBOM JSON path")
    parser.add_argument("--strict", action="store_true", help="Also block on LGPL weak copyleft.")
    args = parser.parse_args()

    rep = run_license_audit(
        args.repo_root,
        args.output_dir,
        strict=True if args.strict else None,
        sbom_path=args.sbom,
    )
    print(json.dumps(rep, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
