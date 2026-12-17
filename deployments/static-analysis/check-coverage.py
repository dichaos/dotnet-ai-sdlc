#!/usr/bin/env python3
"""Merges Coverlet Cobertura XML files and enforces per-assembly line AND branch coverage thresholds."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from pathlib import Path
from typing import Any, Dict, List

ORCH_DIR = Path(__file__).resolve().parents[2] / "ai-automations" / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import load_devsecops_config  # noqa: E402


def is_excluded(assembly_name: str, exclude_patterns: List[str]) -> bool:
    for pat in exclude_patterns:
        if fnmatch.fnmatch(assembly_name, pat) or fnmatch.fnmatch(assembly_name.lower(), pat.lower()):
            return True
    return False


def _parse_condition_coverage(raw: str) -> tuple[int, int]:
    """Parses Cobertura condition-coverage like '50% (1/2)' into (covered, total)."""
    match = re.search(r"\((\d+)\s*/\s*(\d+)\)", raw or "")
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def parse_cobertura_files(xml_paths: List[Path], exclude_patterns: List[str]) -> Dict[str, Dict[str, Any]]:
    """Aggregates per-assembly covered/valid line and branch counts across all XML reports cleanly."""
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

            entry = packages.setdefault(name, {"lines": {}, "branches": {}})
            for cls in pkg.findall(".//class"):
                fname = str(cls.attrib.get("filename", ""))
                for line in cls.findall("./lines/line"):
                    num = str(line.attrib.get("number", ""))
                    hits = int(line.attrib.get("hits", "0") or 0)
                    key = f"{fname}:{num}"
                    prev = entry["lines"].get(key)
                    if prev is None or hits > prev:
                        entry["lines"][key] = hits

                    if str(line.attrib.get("branch", "")).lower() == "true":
                        cov_b, tot_b = _parse_condition_coverage(str(line.attrib.get("condition-coverage", "")))
                        if tot_b > 0:
                            prev_b = entry["branches"].get(key)
                            if prev_b is None or cov_b > prev_b[0]:
                                entry["branches"][key] = (cov_b, max(tot_b, prev_b[1] if prev_b else tot_b))

            if not entry["lines"] and "line-rate" in pkg.attrib:
                rate = float(pkg.attrib.get("line-rate", "0") or 0.0)
                entry["fallback_rate"] = max(entry.get("fallback_rate", 0.0), rate * 100.0)
            if not entry["branches"] and "branch-rate" in pkg.attrib:
                b_rate = float(pkg.attrib.get("branch-rate", "0") or 0.0)
                entry["fallback_branch_rate"] = max(entry.get("fallback_branch_rate", 0.0), b_rate * 100.0)

    summary: Dict[str, Dict[str, Any]] = {}
    for name, data in sorted(packages.items()):
        line_map: Dict[str, int] = data["lines"]
        branch_map: Dict[str, tuple[int, int]] = data["branches"]
        if line_map:
            total = len(line_map)
            covered = sum(1 for h in line_map.values() if h > 0)
            pct = round((covered / total) * 100.0, 2) if total else 100.0
        else:
            total = 0
            covered = 0
            pct = round(float(data.get("fallback_rate", 0.0)), 2)

        if branch_map:
            b_total = sum(v[1] for v in branch_map.values())
            b_covered = sum(v[0] for v in branch_map.values())
            b_pct = round((b_covered / b_total) * 100.0, 2) if b_total else 100.0
        else:
            b_total = 0
            b_covered = 0
            b_pct = round(float(data.get("fallback_branch_rate", 100.0)), 2) if "fallback_branch_rate" in data else None

        summary[name] = {
            "assembly": name,
            "lines_total": total,
            "lines_covered": covered,
            "line_coverage_pct": pct,
            "branches_total": b_total,
            "branches_covered": b_covered,
            "branch_coverage_pct": b_pct,
        }
    return summary


def evaluate_coverage(
    search_dir: Path,
    output_path: Path,
    min_line_pct: float = 90.0,
    min_branch_pct: float = 0.0,
    exclude_patterns: List[str] | None = None,
) -> Dict[str, Any]:
    excludes = exclude_patterns if exclude_patterns is not None else ["*Tests*", "*.Tests", "*.BDD*", "*.Architecture*"]
    xml_files = sorted(search_dir.rglob("coverage.cobertura.xml"))
    assemblies = parse_cobertura_files(xml_files, excludes)

    failing_line = [
        info for info in assemblies.values()
        if info["lines_total"] > 0 and info["line_coverage_pct"] < min_line_pct
    ]
    failing_branch = [
        info for info in assemblies.values()
        if min_branch_pct > 0.0 and info["branches_total"] > 0 and (info["branch_coverage_pct"] or 0.0) < min_branch_pct
    ]
    total_lines = sum(a["lines_total"] for a in assemblies.values())
    total_covered = sum(a["lines_covered"] for a in assemblies.values())
    overall_pct = round((total_covered / total_lines) * 100.0, 2) if total_lines else 0.0

    total_branches = sum(a["branches_total"] for a in assemblies.values())
    covered_branches = sum(a["branches_covered"] for a in assemblies.values())
    overall_branch_pct = round((covered_branches / total_branches) * 100.0, 2) if total_branches else None

    error_msg = ""
    if not xml_files:
        error_msg = "No coverage.cobertura.xml files found."
    elif not assemblies:
        error_msg = "No non-excluded production assemblies found in Cobertura XML (vacuous pass blocked)."

    passed = len(xml_files) > 0 and len(assemblies) > 0 and len(failing_line) == 0 and len(failing_branch) == 0
    failing_names = sorted({f["assembly"] for f in failing_line + failing_branch})

    result: Dict[str, Any] = {
        "passed": passed,
        "error": error_msg,
        "min_threshold_pct": min_line_pct,
        "min_branch_threshold_pct": min_branch_pct,
        "overall_line_coverage_pct": overall_pct,
        "overall_branch_coverage_pct": overall_branch_pct,
        "total_lines": total_lines,
        "covered_lines": total_covered,
        "total_branches": total_branches,
        "covered_branches": covered_branches,
        "cobertura_files_found": len(xml_files),
        "assemblies": list(assemblies.values()),
        "failing_assemblies": failing_names,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge Cobertura coverage XMLs and enforce line + branch thresholds.")
    parser.add_argument("--search-dir", type=Path, default=Path("reports"))
    parser.add_argument("--output", type=Path, default=Path("reports/coverage-summary.json"))
    parser.add_argument("--config", type=Path, default=Path("ai-automations/rules/devsecops.config.json"))
    parser.add_argument("--min-pct", type=float, default=None)
    parser.add_argument("--min-branch-pct", type=float, default=None)
    args = parser.parse_args()

    cfg = load_devsecops_config(config_path=args.config)
    min_pct = args.min_pct if args.min_pct is not None else float(
        cfg.get("coverage_threshold_min", cfg.get("coverage_threshold", 90.0))
    )
    min_branch = args.min_branch_pct if args.min_branch_pct is not None else float(
        cfg.get("coverage_branch_min", 0.0)
    )
    excludes = cfg.get("coverage_exclude", ["*Tests*", "*.Tests", "*.BDD*", "*.Architecture*"])

    result = evaluate_coverage(
        args.search_dir,
        args.output,
        min_line_pct=min_pct,
        min_branch_pct=min_branch,
        exclude_patterns=excludes,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
