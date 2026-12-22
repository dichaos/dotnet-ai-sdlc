#!/usr/bin/env python3
"""Shared SRP Guardrail Module for Dev Triad Evaluators (`triad_guards.py`).

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis`:
- Protected harness tamper detection (`PROTECTED_HARNESS_PATHS`)
- Enricher plan scope enforcement (`allowed_files` / `do_not_touch`)
- Persistent per-ticket cycle budget + duplicate-failure thrashing detection
- Error-first diagnostic compression (`extract_compact_diagnostics`)
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROTECTED_HARNESS_PATHS: tuple[str, ...] = (
    "Directory.Build.props",
    ".editorconfig",
    ".semgrepignore",
    "stryker-config.json",
    ".agents/hooks.json",
    "ai-automations/hooks/",
    "ai-automations/orchestration/triad_evaluator.py",
    "ai-automations/orchestration/triad_guards.py",
    "ai-automations/mcp/ast_parser.py",
    "deployments/ci-gate.sh",
    "deployments/ci-gate.ps1",
    "deployments/ci_gate.py",
    "deployments/static-analysis/",
    "deployments/security-checks/",
    "deployments/reports/",
)


def _strip_rel_prefix(path: str) -> str:
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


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
        norm = _strip_rel_prefix(rel)
        if norm:
            rels.append(norm)
    return rels


def is_protected_harness_path(rel_path: str) -> bool:
    norm = _strip_rel_prefix(rel_path)
    if norm == "Directory.Build.props" or norm.endswith("/Directory.Build.props"):
        return True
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
        if norm.startswith((".agents/.", "deployments/reports/", "reports/")):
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


def compute_failure_signature(compact_diag: Dict[str, Any]) -> str:
    """Computes a stable SHA-256 fingerprint of the root-cause failure summary for thrashing detection."""
    summary = str(compact_diag.get("summary") or "").strip()
    if not summary:
        return ""
    # Normalize volatile temp/timing tokens so identical failures match reliably across retries
    normalized = re.sub(r"\[\d+\s*m?s\]", "[TIME]", summary)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def track_cycle_budget(
    repo_root: Path,
    ticket_id: str,
    max_cycles: int = 5,
    reset: bool = False,
    failure_signature: str = "",
    max_same_failure: int = 2,
) -> Dict[str, Any]:
    """Deterministically persists and enforces both max-cycles cap AND duplicate-failure thrashing detection."""
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", ticket_id.strip()).strip("-") or "default"
    metrics_dir = repo_root / ".agents" / ".metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    state_path = metrics_dir / f"cycles-{slug}.json"

    if reset:
        state_path.unlink(missing_ok=True)
        return {
            "ticket_id": slug,
            "cycle": 0,
            "max_cycles": max_cycles,
            "exceeded": False,
            "thrashing_detected": False,
            "consecutive_same_failures": 0,
            "reset": True,
        }

    prev: Dict[str, Any] = {}
    if state_path.is_file():
        try:
            parsed = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                prev = parsed
        except (OSError, json.JSONDecodeError):
            prev = {}

    next_cycle = int(prev.get("cycle", 0)) + 1
    prev_sig = str(prev.get("last_failure_hash", ""))
    prev_same = int(prev.get("consecutive_same_failures", 0))

    if failure_signature:
        same_count = (prev_same + 1) if (failure_signature == prev_sig) else 1
        eff_sig = failure_signature
    else:
        # Preserve prior failure hash until the current cycle finishes and records its outcome
        same_count = prev_same
        eff_sig = prev_sig

    exceeded = next_cycle > max_cycles
    thrashing = bool(failure_signature) and same_count >= max_same_failure

    payload = {
        "ticket_id": slug,
        "cycle": next_cycle,
        "max_cycles": max_cycles,
        "exceeded": exceeded,
        "last_failure_hash": eff_sig,
        "consecutive_same_failures": same_count,
        "thrashing_detected": thrashing,
        "updatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def record_cycle_failure_signature(
    repo_root: Path,
    ticket_id: str,
    failure_signature: str,
    max_same_failure: int = 2,
) -> Dict[str, Any]:
    """Updates the latest cycle record with a post-run failure hash without incrementing cycle count."""
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", ticket_id.strip()).strip("-") or "default"
    state_path = repo_root / ".agents" / ".metrics" / f"cycles-{slug}.json"
    if not state_path.is_file():
        return {"thrashing_detected": False, "consecutive_same_failures": 0, "last_failure_hash": failure_signature}

    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"thrashing_detected": False, "consecutive_same_failures": 0, "last_failure_hash": failure_signature}

    prev_sig = str(state.get("last_failure_hash", ""))
    prev_same = int(state.get("consecutive_same_failures", 0))
    if failure_signature:
        same_count = (prev_same + 1) if (failure_signature == prev_sig) else 1
    else:
        same_count = 0

    thrashing = bool(failure_signature) and same_count >= max_same_failure
    state["last_failure_hash"] = failure_signature
    state["consecutive_same_failures"] = same_count
    state["thrashing_detected"] = thrashing
    state["updatedAtUtc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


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
    diag = {
        "compiler_error_count": len(compiler_errors),
        "compiler_errors": compiler_errors[:10],
        "failed_test_count": len(failed_tests),
        "failed_tests": failed_tests[:10],
        "violation_count": len(vlist),
        "diagnostic_chars": len(compact_text),
        "summary": compact_text,
    }
    diag["failure_signature"] = compute_failure_signature(diag)
    return diag
