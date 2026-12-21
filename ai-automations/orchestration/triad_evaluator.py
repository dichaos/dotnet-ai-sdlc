#!/usr/bin/env python3
"""Deterministic Evaluator Harness for the Antigravity .NET Dev Triad.

Called by `triad-evaluator-agent` (or directly in lean single-session mode)
during every Triad cycle to verify:
1. Gate-1 approved `.feature` immutability via SHA-256 lockfile (`--lock-feature`).
2. Gate-1 approved 4-Tier Test Pyramid Plan immutability + completeness (`--lock-plan`),
   making missing Unit/Integration/Architecture/BDD test tiers, skipped/commented-out tests,
   or inverted pyramid shapes (`unit < bdd`) hard blocking failures.
3. Optional `--require-locks` fail-closed verification so deleting lockfiles cannot bypass Gate 1.
4. Tree-Sitter AST guardrails across modified `.cs`/`.ts`/`.tsx` files (`ast_parser.py`).
5. `.NET` build (`0` warnings enforced via `Directory.Build.props` or `devsecops.config.json`).
6. Targeted feature BDD / unit test command + full repository test suite regression gate.
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

MCP_DIR = Path(__file__).resolve().parents[1] / "mcp"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

from ai_sdlc_common import (  # noqa: E402
    discover_solution,
    load_devsecops_config,
    read_json_file,
    strip_csharp_comments,
)
from ast_parser import audit_source_guardrails  # noqa: E402

DEFAULT_FEATURE_LOCK = Path(".agents/triad-gate1.lock.json")
DEFAULT_PLAN_LOCK = Path(".agents/triad-gate1-plan.lock.json")
PYRAMID_TIERS = ("unit", "integration", "architecture", "bdd")

# Harness & guardrail files that a feature-coding agent must NOT silently weaken during a Dev Triad loop
PROTECTED_HARNESS_PATHS: tuple[str, ...] = (
    "Directory.Build.props",
    ".editorconfig",
    ".semgrepignore",
    ".agents/hooks.json",
    "ai-automations/hooks/",
    "ai-automations/orchestration/triad_evaluator.py",
    "ai-automations/mcp/ast_parser.py",
    "deployments/ci-gate.sh",
    "deployments/ci-gate.ps1",
    "deployments/static-analysis/",
    "deployments/security-checks/",
    "deployments/reports/",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_pipeline_config(config_path: Path) -> Dict[str, Any]:
    return load_devsecops_config(config_path=config_path)


def resolve_default_solution(repo_root: Path, cfg: Dict[str, Any]) -> str:
    found = discover_solution(repo_root, cfg)
    return found.relative_to(repo_root).as_posix() if found else ""


def resolve_default_bdd_project(repo_root: Path, cfg: Dict[str, Any]) -> str:
    configured = str(cfg.get("bdd_project_path", "")).strip()
    if configured and (repo_root / configured).is_file():
        return configured
    for csproj in sorted(repo_root.rglob("*.csproj")):
        if any(p in ("bin", "obj", "node_modules") for p in csproj.parts):
            continue
        text = csproj.read_text(encoding="utf-8", errors="ignore").lower()
        if "reqnroll" in text or "bdd" in csproj.stem.lower():
            return csproj.relative_to(repo_root).as_posix()
    return ""


def _resolve_locked_path(raw_path: str, repo_root: Path | None) -> Path:
    p = Path(raw_path)
    if p.is_absolute() or repo_root is None:
        return p
    return repo_root / p


def lock_feature_spec(feature_path: Path, lock_path: Path) -> Dict[str, Any]:
    """Locks a Human Gate 1 approved .feature file so the Fixer cannot weaken it."""
    if not feature_path.is_file():
        raise FileNotFoundError(f"Feature file not found: {feature_path}")
    digest = sha256_file(feature_path)
    lock_data = {"feature_path": feature_path.as_posix(), "sha256": digest}
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock_data, indent=2), encoding="utf-8")
    return lock_data


def verify_feature_lock(lock_path: Path, repo_root: Path | None = None, require_lock: bool = False) -> List[str]:
    if not lock_path.is_file():
        if require_lock:
            return [f"Gate-1 Integrity Violation: Required feature lockfile '{lock_path}' is missing."]
        return []
    lock_data = read_json_file(lock_path)
    if not lock_data or "feature_path" not in lock_data or "sha256" not in lock_data:
        return [f"Gate-1 Integrity Violation: Malformed feature lockfile '{lock_path}'."]
    feature_path = _resolve_locked_path(str(lock_data["feature_path"]), repo_root)
    if not feature_path.is_file():
        return [f"Gate-1 Integrity Violation: Approved feature file '{feature_path}' was deleted."]
    current_hash = sha256_file(feature_path)
    if current_hash != lock_data["sha256"]:
        return [
            f"Gate-1 Integrity Violation: '{feature_path}' was modified after Human Gate 1 approval. "
            "The Fixer agent must NEVER weaken or edit approved BDD scenarios."
        ]
    return []


def _extract_tiers(plan_data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    raw_tiers = plan_data.get("tiers") if isinstance(plan_data.get("tiers"), dict) else plan_data
    normalized: Dict[str, Dict[str, Any]] = {}
    for tier in PYRAMID_TIERS:
        entry = raw_tiers.get(tier)
        if isinstance(entry, dict):
            normalized[tier] = entry
    return normalized


def lock_pyramid_plan(plan_path: Path, lock_path: Path) -> Dict[str, Any]:
    """Locks the Human Gate 1 approved 4-tier Test Pyramid Plan JSON."""
    if not plan_path.is_file():
        raise FileNotFoundError(f"Gate-1 pyramid plan not found: {plan_path}")
    raw = read_json_file(plan_path)
    if not raw:
        raise ValueError("Gate-1 pyramid plan must be a valid JSON object.")
    tiers = _extract_tiers(raw)
    missing_keys = [t for t in PYRAMID_TIERS if t not in tiers]
    if missing_keys:
        raise ValueError(f"Gate-1 pyramid plan missing tiers: {missing_keys}")
    for tier, spec in tiers.items():
        if not spec.get("required", True) and not str(spec.get("na_reason", "")).strip():
            raise ValueError(f"Gate-1 pyramid plan tier '{tier}' has required=false without non-empty 'na_reason'.")

    lock_data = {
        "plan_path": plan_path.as_posix(),
        "sha256": sha256_file(plan_path),
        "tiers": tiers,
    }
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock_data, indent=2), encoding="utf-8")
    return lock_data


def verify_pyramid_plan_lock(lock_path: Path, repo_root: Path | None = None, require_lock: bool = False) -> List[str]:
    if not lock_path.is_file():
        if require_lock:
            return [f"Gate-1 Plan Integrity Violation: Required pyramid plan lockfile '{lock_path}' is missing."]
        return []
    lock_data = read_json_file(lock_path)
    if not lock_data or "plan_path" not in lock_data or "sha256" not in lock_data:
        return [f"Gate-1 Plan Integrity Violation: Malformed pyramid plan lockfile '{lock_path}'."]
    plan_path = _resolve_locked_path(str(lock_data["plan_path"]), repo_root)
    if not plan_path.is_file():
        return [f"Gate-1 Plan Integrity Violation: Approved plan '{plan_path}' was deleted."]
    if sha256_file(plan_path) != lock_data["sha256"]:
        return [
            f"Gate-1 Plan Integrity Violation: '{plan_path}' was tampered with after Human Gate 1 approval."
        ]
    return []


def _count_tests_in_file(file_path: Path) -> int:
    """Counts active (non-commented, non-skipped) tests in C#, Gherkin .feature, and TS/JS files."""
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    ext = file_path.suffix.lower()
    if ext == ".cs":
        clean = strip_csharp_comments(text)
        # Exclude [Fact(Skip = ...)] and [Theory(Skip = ...)] so skipped tests cannot game counts
        facts = [
            m for m in re.finditer(r"\[Fact(?:\s*\(([^\)]*)\))?\]", clean)
            if "skip" not in (m.group(1) or "").lower()
        ]
        theories = [
            m for m in re.finditer(r"\[Theory(?:\s*\(([^\)]*)\))?\]", clean)
            if "skip" not in (m.group(1) or "").lower()
        ]
        inlines = len(re.findall(r"\[InlineData\s*\(", clean))
        theory_count = len(theories)
        return len(facts) + (inlines if inlines >= theory_count and theory_count > 0 else theory_count)
    if ext == ".feature":
        return len(re.findall(r"^\s*Scenario(?: Outline)?:", text, flags=re.MULTILINE))
    if ext in (".ts", ".tsx", ".js", ".jsx"):
        clean = strip_csharp_comments(text)
        # Ignore it.skip( / test.skip(
        return len(re.findall(r"\b(?:it|test)\s*\(", clean))
    return 0


def _resolve_target_files(repo_root: Path, patterns: List[str]) -> List[Path]:
    resolved: List[Path] = []
    for pat in patterns:
        candidate = repo_root / pat
        if any(ch in pat for ch in ("*", "?", "[")):
            for match in glob.glob(str(repo_root / pat), recursive=True):
                p = Path(match)
                if p.is_file():
                    resolved.append(p)
        elif candidate.is_file():
            resolved.append(candidate)
    return sorted(set(resolved))


def verify_pyramid_implementation(
    repo_root: Path,
    lock_path: Path,
    require_lock: bool = False,
) -> tuple[bool, Dict[str, Any], List[str]]:
    """Verifies every required tier in the locked Gate-1 Test Pyramid Plan has active tests & valid shape."""
    if not lock_path.is_file():
        if require_lock:
            return False, {}, [f"Gate-1 Plan Integrity Violation: Required pyramid plan lockfile '{lock_path}' is missing."]
        return True, {}, []

    lock_errors = verify_pyramid_plan_lock(lock_path, repo_root=repo_root, require_lock=require_lock)
    if lock_errors:
        return False, {}, lock_errors

    lock_data = read_json_file(lock_path)
    tiers = _extract_tiers(lock_data)
    details: Dict[str, Any] = {}
    violations: List[str] = []

    for tier, spec in tiers.items():
        required = bool(spec.get("required", True))
        na_reason = str(spec.get("na_reason", "")).strip()
        min_tests = int(spec.get("min_tests", 1 if required else 0))
        target_patterns = [str(p) for p in spec.get("target_files", []) if str(p).strip()]

        if not required:
            if not na_reason:
                violations.append(f"Gate-1 Pyramid Violation: Tier '{tier}' marked optional without 'na_reason'.")
            details[tier] = {"required": False, "na_reason": na_reason, "passed": bool(na_reason)}
            continue

        matched_files = _resolve_target_files(repo_root, target_patterns)
        counted = sum(_count_tests_in_file(f) for f in matched_files)
        tier_passed = bool(matched_files) and counted >= max(1, min_tests)

        if tier == "integration" and tier_passed and matched_files:
            combined = "\n".join(f.read_text(encoding="utf-8", errors="ignore") for f in matched_files)
            has_integration_signal = any(
                marker in f.name or marker in combined
                for f in matched_files
                for marker in (
                    "Integration",
                    "Controller",
                    "EfCore",
                    "QueryTests",
                    "CommandTests",
                    "ContractTests",
                    "WebApplicationFactory",
                    "Testcontainers",
                    'Category", "Integration"',
                    "DbContext",
                    "HttpClient",
                )
            )
            if not has_integration_signal:
                tier_passed = False
                violations.append(
                    "Gate-1 Pyramid Violation: Tier 'integration' target files lack integration/contract markers "
                    "(e.g., WebApplicationFactory, Testcontainers, Integration, Controller, QueryTests, EfCoreTests)."
                )

        if not matched_files:
            violations.append(
                f"Gate-1 Pyramid Violation: Required tier '{tier}' has no matching test files for {target_patterns}."
            )
        elif counted < max(1, min_tests):
            violations.append(
                f"Gate-1 Pyramid Violation: Required tier '{tier}' has {counted} active tests, expected >= {min_tests}."
            )

        details[tier] = {
            "required": True,
            "min_tests": min_tests,
            "found_tests": counted,
            "files": [f.relative_to(repo_root).as_posix() if f.is_relative_to(repo_root) else f.as_posix() for f in matched_files],
            "passed": tier_passed,
        }

    # Enforce true pyramid shape (Unit >= BDD) when both tiers are required and implemented
    u = details.get("unit", {})
    b = details.get("bdd", {})
    if u.get("required") and b.get("required") and u.get("found_tests", 0) < b.get("found_tests", 0):
        violations.append(
            f"Gate-1 Pyramid Shape Violation: Inverted pyramid detected (unit={u.get('found_tests', 0)} < bdd={b.get('found_tests', 0)}). "
            "Grow Unit tests without reducing BDD scenarios so Unit >= BDD."
        )

    return len(violations) == 0, details, violations


def collect_all_changed_rel_paths(repo_root: Path) -> List[str]:
    """Returns all modified/added/untracked repo-relative POSIX paths from git status."""
    res = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    rels: List[str] = []
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ")[-1].strip()
        norm = rel.replace("\\", "/").lstrip("./")
        if norm:
            rels.append(norm)
    return rels


def is_protected_harness_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    for pat in PROTECTED_HARNESS_PATHS:
        if pat.endswith("/"):
            if norm.startswith(pat):
                return True
        elif norm == pat:
            return True
    return False


def verify_harness_integrity(changed_paths: List[str], allow_harness_edits: bool = False) -> List[str]:
    """Blocks unauthorized coding-agent edits to guardrails, Roslyn configs, or evaluator scripts."""
    if allow_harness_edits:
        return []
    violations: List[str] = []
    for rel in changed_paths:
        if is_protected_harness_path(rel):
            violations.append(
                f"Harness Integrity Violation: '{rel}' is a protected guardrail/evaluator file and cannot be modified "
                "during a standard feature Dev Triad (pass --allow-harness-edits only for authorized infra tickets)."
            )
    return violations


def _matches_any_pattern(rel_path: str, patterns: List[str]) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    for raw in patterns:
        pat = str(raw).replace("\\", "/").lstrip("./").strip()
        if not pat:
            continue
        if pat.endswith("/"):
            if norm.startswith(pat):
                return True
        elif fnmatch.fnmatch(norm, pat) or norm == pat:
            return True
    return False


def verify_plan_scope(
    changed_paths: List[str],
    allowed_files: List[str] | None = None,
    do_not_touch: List[str] | None = None,
) -> List[str]:
    """Hard-enforces Enricher `allowed_files` and `do_not_touch` boundaries against changed paths."""
    violations: List[str] = []
    dnt = list(do_not_touch or [])
    allowed = list(allowed_files or [])
    for rel in changed_paths:
        norm = rel.replace("\\", "/").lstrip("./")
        if norm.startswith(".agents/.") or norm.startswith("deployments/reports/"):
            continue
        if dnt and _matches_any_pattern(norm, dnt):
            violations.append(
                f"Scope Violation (do_not_touch): '{norm}' is explicitly listed in do_not_touch."
            )
        elif allowed and not _matches_any_pattern(norm, allowed):
            violations.append(
                f"Scope Violation (allowed_files): '{norm}' is outside the approved Enricher allowed_files list."
            )
    return violations


def track_cycle_budget(
    repo_root: Path,
    ticket_id: str,
    max_cycles: int = 5,
    reset: bool = False,
) -> Dict[str, Any]:
    """Deterministically persists and enforces the max-cycle escalation cap per ticket."""
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", ticket_id.strip()).strip("-") or "default"
    metrics_dir = repo_root / ".agents" / ".metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    state_path = metrics_dir / f"cycles-{slug}.json"

    if reset:
        state_path.unlink(missing_ok=True)
        return {"ticket_id": slug, "cycle": 0, "max_cycles": max_cycles, "exceeded": False, "reset": True}

    prev = read_json_file(state_path) or {}
    next_cycle = int(prev.get("cycle", 0)) + 1
    exceeded = next_cycle > max_cycles
    payload = {
        "ticket_id": slug,
        "cycle": next_cycle,
        "max_cycles": max_cycles,
        "exceeded": exceeded,
        "updatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def collect_modified_files(repo_root: Path) -> List[Path]:
    """Returns modified/untracked source files from git status."""
    paths: List[Path] = []
    for rel in collect_all_changed_rel_paths(repo_root):
        full = repo_root / rel
        if full.is_file() and full.suffix in (".cs", ".ts", ".tsx"):
            paths.append(full)
    return paths


def extract_compact_diagnostics(
    build_output: str = "",
    test_output: str = "",
    full_suite_output: str = "",
    violations: List[str] | None = None,
    max_chars: int = 1600,
) -> Dict[str, Any]:
    """Error-first diagnostic compressor: extracts root-cause compiler & test failures (<=400 tokens)."""
    compiler_errors: List[str] = []
    seen_err: set[str] = set()
    for line in build_output.splitlines():
        m = re.search(r"([^\s]+\.(?:cs|csproj)\(\d+,\d+\):\s*error\s+[A-Z0-9]+:.*)", line)
        if m:
            entry = m.group(1).strip()
            if entry not in seen_err:
                seen_err.add(entry)
                compiler_errors.append(entry)
        elif ": error " in line and len(compiler_errors) < 12:
            entry = line.strip()
            if entry not in seen_err:
                seen_err.add(entry)
                compiler_errors.append(entry)

    failed_tests: List[str] = []
    seen_tests: set[str] = set()
    combined_tests = (test_output + "\n" + full_suite_output).splitlines()
    for idx, line in enumerate(combined_tests):
        stripped = line.strip()
        if re.match(r"^(?:Failed|FAIL:?|\[xUnit\.net.*\]\s+.*\s+\[FAIL\])\s+", stripped):
            snippet_lines = [stripped]
            for follow in combined_tests[idx + 1 : idx + 6]:
                fs = follow.strip()
                if fs.startswith(("Error Message:", "Expected:", "Actual:", "Assert.", "System.")):
                    snippet_lines.append(fs[:220])
            block = " | ".join(snippet_lines)
            if block not in seen_tests:
                seen_tests.add(block)
                failed_tests.append(block)

    vlist = list(violations or [])
    summary_parts: List[str] = []
    if vlist:
        summary_parts.append("VIOLATIONS:\n- " + "\n- ".join(vlist[:8]))
    if compiler_errors:
        summary_parts.append("COMPILER_ERRORS:\n- " + "\n- ".join(compiler_errors[:8]))
    if failed_tests:
        summary_parts.append("FAILED_TESTS:\n- " + "\n- ".join(failed_tests[:8]))
    if not summary_parts and (build_output or test_output or full_suite_output):
        fallback = (build_output or test_output or full_suite_output).strip()
        summary_parts.append(fallback[-800:])

    compact_text = "\n".join(summary_parts)[:max_chars]
    return {
        "compiler_error_count": len(compiler_errors),
        "compiler_errors": compiler_errors[:10],
        "failed_test_count": len(failed_tests),
        "failed_tests": failed_tests[:10],
        "violation_count": len(vlist),
        "diagnostic_chars": len(compact_text),
        "summary": compact_text,
    }


def _record_triad_metric(repo_root: Path, report: Dict[str, Any]) -> None:
    if os.environ.get("AI_SDLC_DISABLE_METRICS", "").strip().lower() in ("1", "true", "yes"):
        return
    try:
        metrics_dir = repo_root / ".agents" / ".metrics"
        metrics_dir.mkdir(parents=True, exist_ok=True)
        diag = report.get("compact_diagnostics") or {}
        rec = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "all_green": bool(report.get("all_green")),
            "gate1_ok": bool(report.get("gate1_integrity_passed")),
            "pyramid_ok": bool(report.get("pyramid_passed")),
            "ast_ok": bool(report.get("ast_passed")),
            "build_ok": bool(report.get("build_passed")),
            "tests_ok": bool(report.get("tests_passed")),
            "full_suite_ok": bool(report.get("full_suite_passed")),
            "compiler_error_count": int(diag.get("compiler_error_count", 0)),
            "failed_test_count": int(diag.get("failed_test_count", 0)),
            "diagnostic_chars": int(diag.get("diagnostic_chars", 0)),
        }
        with (metrics_dir / "triad-runs.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def run_evaluation(
    repo_root: Path,
    lock_path: Path | None = None,
    plan_lock_path: Path | None = None,
    build_cmd: str = "",
    test_cmd: str = "",
    full_test_cmd: str = "",
    explicit_files: List[Path] | None = None,
    require_locks: bool = False,
    record_metrics: bool = False,
    check_harness_integrity: bool = False,
    allow_harness_edits: bool = False,
    allowed_files: List[str] | None = None,
    do_not_touch: List[str] | None = None,
    ticket_id: str = "",
    max_cycles: int = 5,
    changed_paths_override: List[str] | None = None,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "all_green": False,
        "gate1_integrity_passed": True,
        "pyramid_passed": True,
        "pyramid_details": {},
        "harness_integrity_passed": True,
        "scope_passed": True,
        "cycle_budget": {},
        "ast_passed": True,
        "build_passed": True,
        "tests_passed": True,
        "full_suite_passed": True,
        "violations": [],
        "build_output": "",
        "test_output": "",
        "full_suite_output": "",
        "compact_diagnostics": {},
    }

    def _finalize() -> Dict[str, Any]:
        report["compact_diagnostics"] = extract_compact_diagnostics(
            build_output=report["build_output"],
            test_output=report["test_output"],
            full_suite_output=report["full_suite_output"],
            violations=report["violations"],
        )
        if record_metrics:
            _record_triad_metric(repo_root, report)
        return report

    # 0. Script-enforced cycle budget cap (when --ticket-id is provided)
    if ticket_id:
        cb = track_cycle_budget(repo_root, ticket_id=ticket_id, max_cycles=max_cycles)
        report["cycle_budget"] = cb
        if cb["exceeded"]:
            report["violations"].append(
                f"Cycle Budget Exceeded: Ticket '{cb['ticket_id']}' reached cycle {cb['cycle']} > max {cb['max_cycles']}. "
                "HALT autonomous loop, write deployments/reports/triad/escalation-report.md, and request human intervention."
            )
            return _finalize()

    # 0b. Harness integrity & Enricher scope enforcement against changed files
    if check_harness_integrity or allowed_files or do_not_touch:
        changed_rels = (
            list(changed_paths_override)
            if changed_paths_override is not None
            else collect_all_changed_rel_paths(repo_root)
        )
        if check_harness_integrity:
            h_errs = verify_harness_integrity(changed_rels, allow_harness_edits=allow_harness_edits)
            if h_errs:
                report["harness_integrity_passed"] = False
                report["violations"].extend(h_errs)
                return _finalize()
        if allowed_files or do_not_touch:
            s_errs = verify_plan_scope(changed_rels, allowed_files=allowed_files, do_not_touch=do_not_touch)
            if s_errs:
                report["scope_passed"] = False
                report["violations"].extend(s_errs)
                return _finalize()

    # 1. Verify Human Gate 1 .feature immutability
    if lock_path is not None:
        lock_errors = verify_feature_lock(lock_path, repo_root=repo_root, require_lock=require_locks)
        if lock_errors:
            report["gate1_integrity_passed"] = False
            report["violations"].extend(lock_errors)
            return _finalize()
    elif require_locks:
        report["gate1_integrity_passed"] = False
        report["violations"].append("Gate-1 Integrity Violation: --require-locks set but no feature lock path provided.")
        return _finalize()

    # 2. Verify Gate-1 4-Tier Test Pyramid Plan immutability + active test counts + pyramid shape
    if plan_lock_path is not None:
        pyr_ok, pyr_details, pyr_violations = verify_pyramid_implementation(
            repo_root, plan_lock_path, require_lock=require_locks
        )
        report["pyramid_details"] = pyr_details
        if not pyr_ok:
            report["pyramid_passed"] = False
            report["violations"].extend(pyr_violations)
            return _finalize()
    elif require_locks:
        report["pyramid_passed"] = False
        report["violations"].append("Gate-1 Plan Integrity Violation: --require-locks set but no pyramid plan lock path provided.")
        return _finalize()

    # 3. Tree-Sitter AST Audit across candidate files
    target_files = explicit_files if explicit_files is not None else collect_modified_files(repo_root)
    for fpath in target_files:
        try:
            rel = fpath.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            rel = fpath.as_posix()
        code = fpath.read_text(encoding="utf-8", errors="replace")
        ast_res = audit_source_guardrails(rel, code, repo_root=repo_root)
        if not ast_res["passed"]:
            report["ast_passed"] = False
            report["violations"].extend(ast_res["violations"])

    if not report["ast_passed"]:
        return _finalize()

    # 4. Compile check (enforces zero warnings via Directory.Build.props / -warnaserror)
    if build_cmd:
        build_res = subprocess.run(shlex.split(build_cmd), cwd=repo_root, capture_output=True, text=True)
        report["build_output"] = (build_res.stdout + "\n" + build_res.stderr)[-4000:].strip()
        if build_res.returncode != 0:
            report["build_passed"] = False
            return _finalize()

    # 5. Targeted Feature-level BDD / unit test execution
    if test_cmd:
        test_res = subprocess.run(shlex.split(test_cmd), cwd=repo_root, capture_output=True, text=True)
        report["test_output"] = (test_res.stdout + "\n" + test_res.stderr)[-4000:].strip()
        if test_res.returncode != 0:
            report["tests_passed"] = False
            return _finalize()

    # 6. Full repository regression test suite
    if full_test_cmd:
        full_res = subprocess.run(shlex.split(full_test_cmd), cwd=repo_root, capture_output=True, text=True)
        report["full_suite_output"] = (full_res.stdout + "\n" + full_res.stderr)[-4000:].strip()
        if full_res.returncode != 0:
            report["full_suite_passed"] = False
            return _finalize()

    report["all_green"] = True
    return _finalize()


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic .NET Dev Triad Evaluator")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root path")
    parser.add_argument("--config", type=Path, default=Path("ai-automations/rules/devsecops.config.json"))
    parser.add_argument("--lock-feature", type=Path, help="Lock a Gate-1 approved .feature file and exit")
    parser.add_argument("--lock-file", type=Path, default=DEFAULT_FEATURE_LOCK)
    parser.add_argument("--lock-plan", type=Path, help="Lock a Gate-1 approved 4-tier Test Pyramid Plan JSON and exit")
    parser.add_argument("--plan-lock-file", type=Path, default=DEFAULT_PLAN_LOCK)
    parser.add_argument("--require-locks", action="store_true", help="Fail closed if Gate-1 lockfiles are missing")
    parser.add_argument("--build-cmd", type=str, default="", help="Project build command")
    parser.add_argument("--test-cmd", type=str, default="", help="Targeted feature BDD/unit test command")
    parser.add_argument("--full-test-cmd", type=str, default="", help="Full repository regression test suite command")
    parser.add_argument("--feature-slug", type=str, default="", help="Optional BDD tag/slug filter")
    parser.add_argument("--check-harness-integrity", action="store_true", help="Fail if protected guardrail/evaluator files were modified")
    parser.add_argument("--allow-harness-edits", action="store_true", help="Explicitly permit edits to protected harness files")
    parser.add_argument("--scope-plan", type=Path, help="Optional Enricher JSON plan file containing allowed_files / do_not_touch")
    parser.add_argument("--ticket-id", type=str, default="", help="Ticket slug for script-enforced max-cycles tracking")
    parser.add_argument("--max-cycles", type=int, default=5, help="Hard cycle cap when --ticket-id is set (default: 5)")
    parser.add_argument("--reset-cycles", action="store_true", help="Reset persisted cycle counter for --ticket-id and exit")
    args = parser.parse_args()

    if args.reset_cycles:
        if not args.ticket_id:
            raise SystemExit("--reset-cycles requires --ticket-id")
        res = track_cycle_budget(args.repo_root, ticket_id=args.ticket_id, max_cycles=args.max_cycles, reset=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.lock_feature:
        data = lock_feature_spec(args.lock_feature, args.lock_file)
        print(json.dumps({"status": "locked_feature", **data}, indent=2))
        return 0

    if args.lock_plan:
        data = lock_pyramid_plan(args.lock_plan, args.plan_lock_file)
        print(json.dumps({"status": "locked_plan", **data}, indent=2))
        return 0

    allowed_files: List[str] | None = None
    do_not_touch: List[str] | None = None
    if args.scope_plan:
        sp = read_json_file(args.scope_plan) or {}
        if isinstance(sp.get("allowed_files"), list):
            allowed_files = [str(x) for x in sp["allowed_files"]]
        if isinstance(sp.get("do_not_touch"), list):
            do_not_touch = [str(x) for x in sp["do_not_touch"]]

    cfg = load_pipeline_config(args.repo_root / args.config if not args.config.is_absolute() else args.config)
    sln = resolve_default_solution(args.repo_root, cfg)
    bdd_proj = resolve_default_bdd_project(args.repo_root, cfg)

    build_cmd = args.build_cmd or str(cfg.get("build_command", "")).strip() or (f'dotnet build "{sln}" --nologo' if sln else "")
    test_cmd = args.test_cmd or str(cfg.get("feature_test_command", "")).strip()
    if not test_cmd and bdd_proj:
        test_cmd = f'dotnet test "{bdd_proj}" --nologo'
    if test_cmd and args.feature_slug and "--filter" not in test_cmd:
        test_cmd = f'{test_cmd} --filter "FullyQualifiedName~{args.feature_slug}"'

    full_test_cmd = args.full_test_cmd or str(cfg.get("full_test_command", "")).strip() or (f'dotnet test "{sln}" --nologo' if sln else "")

    feature_lock = args.lock_file if (args.lock_file.is_file() or args.require_locks) else None
    plan_lock = args.plan_lock_file if (args.plan_lock_file.is_file() or args.require_locks) else None

    report = run_evaluation(
        repo_root=args.repo_root,
        lock_path=feature_lock,
        plan_lock_path=plan_lock,
        build_cmd=build_cmd,
        test_cmd=test_cmd,
        full_test_cmd=full_test_cmd,
        require_locks=args.require_locks,
        record_metrics=True,
        check_harness_integrity=args.check_harness_integrity,
        allow_harness_edits=args.allow_harness_edits,
        allowed_files=allowed_files,
        do_not_touch=do_not_touch,
        ticket_id=args.ticket_id,
        max_cycles=args.max_cycles,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["all_green"] else 1


if __name__ == "__main__":
    sys.exit(main())
