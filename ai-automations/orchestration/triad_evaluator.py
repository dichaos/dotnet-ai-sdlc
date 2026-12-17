#!/usr/bin/env python3
"""Deterministic Evaluator Harness for the Antigravity .NET Dev Triad.

Called by `triad-evaluator-agent` (or directly in lean single-session mode)
during every Triad cycle to verify:
1. Gate-1 approved `.feature` immutability via SHA-256 lockfile (`--lock-feature`).
2. Gate-1 approved 4-Tier Test Pyramid Plan immutability + completeness (`--lock-plan`),
   making missing Unit/Integration/Architecture/BDD test tiers a hard blocking failure.
3. Tree-Sitter AST guardrails across modified `.cs`/`.ts`/`.tsx` files (`ast_parser.py`).
4. `.NET` build (`0` warnings enforced via `Directory.Build.props` or `devsecops.config.json`).
5. Targeted feature BDD / unit test command + full repository test suite regression gate.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

MCP_DIR = Path(__file__).resolve().parents[1] / "mcp"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

from ast_parser import audit_source_guardrails

DEFAULT_FEATURE_LOCK = Path(".agents/triad-gate1.lock.json")
DEFAULT_PLAN_LOCK = Path(".agents/triad-gate1-plan.lock.json")
PYRAMID_TIERS = ("unit", "integration", "architecture", "bdd")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_pipeline_config(config_path: Path) -> Dict[str, Any]:
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def resolve_default_solution(repo_root: Path, cfg: Dict[str, Any]) -> str:
    configured = str(cfg.get("solution_path", "")).strip()
    if configured and (repo_root / configured).is_file():
        return configured
    for ext in ("*.sln", "*.slnx"):
        matches = sorted(repo_root.glob(ext))
        if matches:
            return matches[0].relative_to(repo_root).as_posix()
        deep_matches = sorted(repo_root.rglob(ext))
        if deep_matches:
            return deep_matches[0].relative_to(repo_root).as_posix()
    return ""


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


def lock_feature_spec(feature_path: Path, lock_path: Path) -> Dict[str, Any]:
    """Locks a Human Gate 1 approved .feature file so the Fixer cannot weaken it."""
    if not feature_path.is_file():
        raise FileNotFoundError(f"Feature file not found: {feature_path}")
    digest = sha256_file(feature_path)
    lock_data = {"feature_path": feature_path.as_posix(), "sha256": digest}
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock_data, indent=2), encoding="utf-8")
    return lock_data


def verify_feature_lock(lock_path: Path) -> List[str]:
    if not lock_path.is_file():
        return []
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    feature_path = Path(lock_data["feature_path"])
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
    raw = json.loads(plan_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Gate-1 pyramid plan must be a JSON object.")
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


def verify_pyramid_plan_lock(lock_path: Path) -> List[str]:
    if not lock_path.is_file():
        return []
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    plan_path = Path(lock_data["plan_path"])
    if not plan_path.is_file():
        return [f"Gate-1 Plan Integrity Violation: Approved plan '{plan_path}' was deleted."]
    if sha256_file(plan_path) != lock_data["sha256"]:
        return [
            f"Gate-1 Plan Integrity Violation: '{plan_path}' was tampered with after Human Gate 1 approval."
        ]
    return []


def _count_tests_in_file(file_path: Path) -> int:
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    ext = file_path.suffix.lower()
    if ext == ".cs":
        facts = len(re.findall(r"\[Fact(?:\s*\([^\)]*\))?\]", text))
        theories = len(re.findall(r"\[Theory(?:\s*\([^\)]*\))?\]", text))
        inlines = len(re.findall(r"\[InlineData\s*\(", text))
        # Each [Theory] with InlineData contributes max(1, inline count) scenarios; pure [Fact] is 1 each.
        return facts + (inlines if inlines >= theories and theories > 0 else theories)
    if ext == ".feature":
        return len(re.findall(r"^\s*Scenario(?: Outline)?:", text, flags=re.MULTILINE))
    if ext in (".ts", ".tsx", ".js", ".jsx"):
        return len(re.findall(r"\b(?:it|test)\s*\(", text))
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


def verify_pyramid_implementation(repo_root: Path, lock_path: Path) -> tuple[bool, Dict[str, Any], List[str]]:
    """Verifies every required tier in the locked Gate-1 Test Pyramid Plan has concrete tests on disk."""
    if not lock_path.is_file():
        return True, {}, []

    lock_errors = verify_pyramid_plan_lock(lock_path)
    if lock_errors:
        return False, {}, lock_errors

    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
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

        # Verify integration tier actually includes integration/contract signals if explicit files exist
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
                f"Gate-1 Pyramid Violation: Required tier '{tier}' has {counted} tests, expected >= {min_tests}."
            )

        details[tier] = {
            "required": True,
            "min_tests": min_tests,
            "found_tests": counted,
            "files": [f.relative_to(repo_root).as_posix() if f.is_relative_to(repo_root) else f.as_posix() for f in matched_files],
            "passed": tier_passed,
        }

    return len(violations) == 0, details, violations


def collect_modified_files(repo_root: Path) -> List[Path]:
    """Returns modified/untracked source files from git status."""
    res = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    paths: List[Path] = []
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ")[-1].strip()
        full = repo_root / rel
        if full.is_file() and full.suffix in (".cs", ".ts", ".tsx"):
            paths.append(full)
    return paths


def run_evaluation(
    repo_root: Path,
    lock_path: Path | None = None,
    plan_lock_path: Path | None = None,
    build_cmd: str = "",
    test_cmd: str = "",
    full_test_cmd: str = "",
    explicit_files: List[Path] | None = None,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "all_green": False,
        "gate1_integrity_passed": True,
        "pyramid_passed": True,
        "pyramid_details": {},
        "ast_passed": True,
        "build_passed": True,
        "tests_passed": True,
        "full_suite_passed": True,
        "violations": [],
        "build_output": "",
        "test_output": "",
        "full_suite_output": "",
    }

    # 1. Verify Human Gate 1 .feature immutability
    if lock_path is not None:
        lock_errors = verify_feature_lock(lock_path)
        if lock_errors:
            report["gate1_integrity_passed"] = False
            report["violations"].extend(lock_errors)
            return report

    # 2. Verify Gate-1 4-Tier Test Pyramid Plan immutability + concrete test counts
    if plan_lock_path is not None:
        pyr_ok, pyr_details, pyr_violations = verify_pyramid_implementation(repo_root, plan_lock_path)
        report["pyramid_details"] = pyr_details
        if not pyr_ok:
            report["pyramid_passed"] = False
            report["violations"].extend(pyr_violations)
            return report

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
        return report

    # 4. Compile check (enforces zero warnings via Directory.Build.props / -warnaserror)
    if build_cmd:
        build_res = subprocess.run(shlex.split(build_cmd), cwd=repo_root, capture_output=True, text=True)
        report["build_output"] = (build_res.stdout + "\n" + build_res.stderr)[-2000:].strip()
        if build_res.returncode != 0:
            report["build_passed"] = False
            return report

    # 5. Targeted Feature-level BDD / unit test execution
    if test_cmd:
        test_res = subprocess.run(shlex.split(test_cmd), cwd=repo_root, capture_output=True, text=True)
        report["test_output"] = (test_res.stdout + "\n" + test_res.stderr)[-2500:].strip()
        if test_res.returncode != 0:
            report["tests_passed"] = False
            return report

    # 6. Full repository regression test suite
    if full_test_cmd:
        full_res = subprocess.run(shlex.split(full_test_cmd), cwd=repo_root, capture_output=True, text=True)
        report["full_suite_output"] = (full_res.stdout + "\n" + full_res.stderr)[-2500:].strip()
        if full_res.returncode != 0:
            report["full_suite_passed"] = False
            return report

    report["all_green"] = True
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic .NET Dev Triad Evaluator")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root path")
    parser.add_argument("--config", type=Path, default=Path("ai-automations/rules/devsecops.config.json"))
    parser.add_argument("--lock-feature", type=Path, help="Lock a Gate-1 approved .feature file and exit")
    parser.add_argument("--lock-file", type=Path, default=DEFAULT_FEATURE_LOCK)
    parser.add_argument("--lock-plan", type=Path, help="Lock a Gate-1 approved 4-tier Test Pyramid Plan JSON and exit")
    parser.add_argument("--plan-lock-file", type=Path, default=DEFAULT_PLAN_LOCK)
    parser.add_argument("--build-cmd", type=str, default="", help="Project build command")
    parser.add_argument("--test-cmd", type=str, default="", help="Targeted feature BDD/unit test command")
    parser.add_argument("--full-test-cmd", type=str, default="", help="Full repository regression test suite command")
    parser.add_argument("--feature-slug", type=str, default="", help="Optional BDD tag/slug filter")
    args = parser.parse_args()

    if args.lock_feature:
        data = lock_feature_spec(args.lock_feature, args.lock_file)
        print(json.dumps({"status": "locked_feature", **data}, indent=2))
        return 0

    if args.lock_plan:
        data = lock_pyramid_plan(args.lock_plan, args.plan_lock_file)
        print(json.dumps({"status": "locked_plan", **data}, indent=2))
        return 0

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

    feature_lock = args.lock_file if args.lock_file.is_file() else None
    plan_lock = args.plan_lock_file if args.plan_lock_file.is_file() else None

    report = run_evaluation(
        repo_root=args.repo_root,
        lock_path=feature_lock,
        plan_lock_path=plan_lock,
        build_cmd=build_cmd,
        test_cmd=test_cmd,
        full_test_cmd=full_test_cmd,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["all_green"] else 1


if __name__ == "__main__":
    sys.exit(main())
