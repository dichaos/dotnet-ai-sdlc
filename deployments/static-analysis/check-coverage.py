#!/usr/bin/env python3
"""Merges Coverlet Cobertura XML files and enforces per-assembly line coverage threshold."""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from pathlib import Path
from typing import Any, Dict, List


def load_config(config_path: Path) -> Dict[str, Any]:
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def is_excluded(assembly_name: str, exclude_patterns: List[str]) -> bool:
    for pat in exclude_patterns:
        if fnmatch.fnmatch(assembly_name, pat) or fnmatch.fnmatch(assembly_name.lower(), pat.lower()):
            return True
    return False


def parse_cobertura_files(xml_paths: List[Path], exclude_patterns: List[str]) -> Dict[str, Dict[str, Any]]:
    """Aggregates per-assembly covered/valid line counts across all XML reports cleanly."""
    packages: Dict[str, Dict[str, Any]] = {}
    for xml_path in xml_paths:
        try:
            tree = ET.parse(xml_path)  # nosemgrep: python.lang.security.use-defused-xml-parse.use-defused-xml-parse
            root = tree.getroot()
        except (ET.ParseError, OSError):
            continue

        for pkg in root.findall(".//package"):
            name = str(pkg.attrib.get("name", "unknown")).strip()
            if not name or is_excluded(name, exclude_patterns):
                continue

            entry = packages.setdefault(name, {"lines": {}})
            # Merge line hits across test assemblies using max hit count per (filename, line_number)
            for cls in pkg.findall(".//class"):
                fname = str(cls.attrib.get("filename", ""))
                for line in cls.findall("./lines/line"):
                    num = str(line.attrib.get("number", ""))
                    hits = int(line.attrib.get("hits", "0") or 0)
                    key = f"{fname}:{num}"
                    prev = entry["lines"].get(key)
                    if prev is None or hits > prev:
                        entry["lines"][key] = hits

            # Fallback if <lines> at class level wasn't emitted
            if not entry["lines"] and "line-rate" in pkg.attrib:
                rate = float(pkg.attrib.get("line-rate", "0") or 0.0)
                entry["fallback_rate"] = max(entry.get("fallback_rate", 0.0), rate * 100.0)

    summary: Dict[str, Dict[str, Any]] = {}
    for name, data in sorted(packages.items()):
        line_map: Dict[str, int] = data["lines"]
        if line_map:
            total = len(line_map)
            covered = sum(1 for h in line_map.values() if h > 0)
            pct = round((covered / total) * 100.0, 2) if total else 100.0
        else:
            total = 0
            covered = 0
            pct = round(float(data.get("fallback_rate", 100.0)), 2)
        summary[name] = {
            "assembly": name,
            "lines_total": total,
            "lines_covered": covered,
            "line_coverage_pct": pct,
        }
    return summary


def evaluate_coverage(
    search_dir: Path,
    output_path: Path,
    min_line_pct: float = 90.0,
    exclude_patterns: List[str] | None = None,
) -> Dict[str, Any]:
    excludes = exclude_patterns if exclude_patterns is not None else ["*Tests*", "*.Tests", "*.BDD*", "*.Architecture*"]
    xml_files = sorted(search_dir.rglob("coverage.cobertura.xml"))
    assemblies = parse_cobertura_files(xml_files, excludes)

    failing = [
        info for info in assemblies.values()
        if info["lines_total"] > 0 and info["line_coverage_pct"] < min_line_pct
    ]
    total_lines = sum(a["lines_total"] for a in assemblies.values())
    total_covered = sum(a["lines_covered"] for a in assemblies.values())
    overall_pct = round((total_covered / total_lines) * 100.0, 2) if total_lines else 0.0

    passed = len(xml_files) > 0 and len(failing) == 0
    if not assemblies and xml_files:
        passed = True

    result: Dict[str, Any] = {
        "passed": passed,
        "min_threshold_pct": min_line_pct,
        "overall_line_coverage_pct": overall_pct,
        "total_lines": total_lines,
        "covered_lines": total_covered,
        "cobertura_files_found": len(xml_files),
        "assemblies": list(assemblies.values()),
        "failing_assemblies": [f["assembly"] for f in failing],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge Cobertura coverage XMLs and enforce per-assembly threshold.")
    parser.add_argument("--search-dir", type=Path, default=Path("reports"))
    parser.add_argument("--output", type=Path, default=Path("reports/coverage-summary.json"))
    parser.add_argument("--config", type=Path, default=Path("ai-automations/rules/devsecops.config.json"))
    parser.add_argument("--min-pct", type=float, default=None)
    args = parser.parse_args()

    cfg = load_config(args.config)
    min_pct = args.min_pct if args.min_pct is not None else float(
        cfg.get("coverage_threshold_min", cfg.get("coverage_threshold", 90.0))
    )
    excludes = cfg.get("coverage_exclude", ["*Tests*", "*.Tests", "*.BDD*", "*.Architecture*"])

    result = evaluate_coverage(args.search_dir, args.output, min_line_pct=min_pct, exclude_patterns=excludes)
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
