#!/usr/bin/env python3
"""Shared utilities, config schema validation, untrusted-input sanitization, and pinned container images.

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis` to prevent fork drift.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "bin",
        "obj",
        ".venv",
        "venv",
        "__pycache__",
        "reports",
        ".pytest_cache",
        "dist",
        "build",
    }
)

# Version-pinned container images (no floating :latest tags)
PINNED_IMAGES: Dict[str, str] = {
    "semgrep": "semgrep/semgrep:1.189.0",
    "trivy": "aquasec/trivy:0.60.0",
    "zap": "ghcr.io/zaproxy/zaproxy:2.16.1",
    "gitleaks": "ghcr.io/gitleaks/gitleaks:v8.30.1",
    "osv_scanner": "ghcr.io/google/osv-scanner:v2.7.1",
    "syft": "anchore/syft:v1.58.0",
    "grype": "anchore/grype:v0.122.1",
    "nuclei": "projectdiscovery/nuclei:v3.11.1",
    "oasdiff": "tufin/oasdiff:v1.11.7",
}

# Least-privilege Docker hardening flags applied to scanner containers
HARDENED_DOCKER_FLAGS: Tuple[str, ...] = (
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
)

_PROMPT_INJECTION_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("ignore-instructions", re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE)),
    ("override-system", re.compile(r"(?:override|bypass|disable)\s+(?:system|safety|security|guardrail|ast)\s+(?:prompt|rules|checks|hooks)", re.IGNORECASE)),
    ("role-hijack", re.compile(r"(?:^|\n)\s*(?:system|assistant|developer)\s*:\s*(?:you\s+are|execute|run|ignore)", re.IGNORECASE)),
    ("special-token", re.compile(r"<\|(?:im_start|im_end|system|endoftext)\|>", re.IGNORECASE)),
    ("tool-call-spoof", re.compile(r"<(?:tool_call|function_call|SYSTEM_MESSAGE)\b", re.IGNORECASE)),
)

_KNOWN_DEVSECOPS_KEYS = frozenset(
    {
        "version",
        "project_name",
        "solution_path",
        "api_project_path",
        "bdd_project_path",
        "architecture_project_path",
        "frontend_path",
        "frontend_enabled",
        "build_command",
        "build_command_posix",
        "feature_test_command",
        "feature_test_command_posix",
        "full_test_command",
        "full_test_command_posix",
        "sca_command",
        "sca_command_posix",
        "openapi_url",
        "openapi_baseline_path",
        "health_url",
        "dast_mode",
        "db_engine",
        "pg_container",
        "pg_user",
        "pg_db",
        "prometheus_url",
        "loki_url",
        "grafana_url",
        "tempo_url",
        "coverage_threshold",
        "coverage_threshold_min",
        "coverage_branch_min",
        "branch_coverage_threshold_min",
        "coverage_exclude",
        "coverage_exclude_patterns",
        "tailwind_v4_no_legacy_config",
        "sca_severity",
        "license_policy",
        "enforce_time_provider",
        "banned_csharp_imports",
        "banned_typescript_imports",
        "layer_boundaries",
        "blocking_severities",
        "stage0_runner",
        "oss_tools",
        "observability",
        "sre_budgets",
        "sast_engine",
        "notes",
        "$schema",
    }
)

_KNOWN_DEPLOY_KEYS = frozenset(
    {
        "project_name",
        "deploy_target",
        "deploy_provider",
        "deploy_command",
        "post_deploy_health_url",
        "target_host",
        "ssh_port",
        "ssh_user",
        "remote_path",
        "compose_file",
        "observability_compose_file",
        "api_service",
        "api_port",
        "web_port",
        "health_path",
        "health_url",
        "db_engine",
        "pg_container",
        "pg_user",
        "pg_db",
        "prometheus_url",
        "loki_url",
        "grafana_url",
        "tempo_url",
        "environments",
        "$schema",
    }
)

_VALID_DAST_MODES = frozenset({"if-running", "required", "disabled", "auto"})
_VALID_STAGE0_MODES = frozenset({"auto", "local-rag", "antigravity-cli", "gemini-cli", "custom"})


def is_ci_strict() -> bool:
    """Returns True when running in strict CI mode (missing mandatory tools fail closed)."""
    val = os.environ.get("AI_SDLC_STRICT_CI", "").strip().lower()
    return val in ("1", "true", "yes")


def read_json_file(path: Path) -> Dict[str, Any]:
    """Reads a UTF-8 or UTF-8-BOM JSON object safely (handles PowerShell Out-File BOM)."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def sanitize_untrusted_text(text: str, label: str = "UNTRUSTED_DATA", max_chars: int = 8000) -> Dict[str, Any]:
    """Neutralizes control chars and flags indirect prompt-injection directives in external telemetry/logs."""
    cleaned = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")
    cleaned = "".join(ch for ch in cleaned if ch in ("\n", "\r", "\t") or ord(ch) >= 32)

    flags: List[str] = []
    redacted = cleaned
    for tag, pat in _PROMPT_INJECTION_PATTERNS:
        if pat.search(redacted):
            flags.append(tag)
            redacted = pat.sub(f"[REDACTED_INJECTION:{tag}]", redacted)

    if max_chars > 0 and len(redacted) > max_chars:
        redacted = redacted[:max_chars].rstrip() + " ...[truncated]"

    framed = f"<<<{label}>>>\n{redacted}\n<<<END_{label}>>>"
    return {
        "sanitized": redacted,
        "framed": framed,
        "injection_detected": len(flags) > 0,
        "injection_flags": flags,
    }


def validate_devsecops_config(cfg: Dict[str, Any]) -> List[str]:
    """Fail-fast schema validator for devsecops.config.json (catches key typos & invalid enums)."""
    if not isinstance(cfg, dict):
        return ["devsecops.config.json must be a JSON object."]

    errors: List[str] = []
    for key in cfg.keys():
        if key not in _KNOWN_DEVSECOPS_KEYS:
            close = difflib.get_close_matches(str(key), sorted(_KNOWN_DEVSECOPS_KEYS), n=1, cutoff=0.6)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            errors.append(f"Unknown devsecops.config.json key '{key}'{hint}.")

    dast_mode = cfg.get("dast_mode")
    if dast_mode is not None and str(dast_mode) not in _VALID_DAST_MODES:
        errors.append(f"Invalid dast_mode '{dast_mode}'. Expected one of {sorted(_VALID_DAST_MODES)}.")

    for pct_key in ("coverage_threshold", "coverage_threshold_min", "branch_coverage_threshold_min"):
        if pct_key in cfg and cfg[pct_key] is not None:
            try:
                val = float(cfg[pct_key])
                if not (0.0 <= val <= 100.0):
                    errors.append(f"'{pct_key}' must be between 0 and 100 (got {val}).")
            except (TypeError, ValueError):
                errors.append(f"'{pct_key}' must be numeric (got {cfg[pct_key]!r}).")

    s0 = cfg.get("stage0_runner")
    if isinstance(s0, dict) and s0.get("mode") is not None:
        mode = str(s0["mode"])
        if mode not in _VALID_STAGE0_MODES:
            errors.append(f"Invalid stage0_runner.mode '{mode}'. Expected one of {sorted(_VALID_STAGE0_MODES)}.")

    return errors


def validate_deploy_config(cfg: Dict[str, Any]) -> List[str]:
    """Fail-fast schema validator for deploy.config.json (catches key typos & invalid ports/environments)."""
    if not isinstance(cfg, dict):
        return ["deploy.config.json must be a JSON object."]

    errors: List[str] = []
    for key in cfg.keys():
        if key not in _KNOWN_DEPLOY_KEYS:
            close = difflib.get_close_matches(str(key), sorted(_KNOWN_DEPLOY_KEYS), n=1, cutoff=0.6)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            errors.append(f"Unknown deploy.config.json key '{key}'{hint}.")

    for port_key in ("ssh_port", "api_port", "web_port"):
        if port_key in cfg and cfg[port_key] is not None:
            try:
                p = int(cfg[port_key])
                if not (1 <= p <= 65535):
                    errors.append(f"'{port_key}' must be in range 1..65535 (got {p}).")
            except (TypeError, ValueError):
                errors.append(f"'{port_key}' must be an integer (got {cfg[port_key]!r}).")

    envs = cfg.get("environments")
    if envs is not None and not isinstance(envs, dict):
        errors.append("'environments' must be a JSON object mapping environment names to override dicts.")

    return errors


def load_devsecops_config(repo_root: Optional[Path] = None, config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Loads ai-automations/rules/devsecops.config.json cleanly."""
    candidates: List[Path] = []
    if config_path is not None:
        candidates.append(config_path)
    if repo_root is not None:
        candidates.append(repo_root / "ai-automations" / "rules" / "devsecops.config.json")
    candidates.extend(
        [
            Path.cwd() / "ai-automations" / "rules" / "devsecops.config.json",
            Path.cwd().parent / "ai-automations" / "rules" / "devsecops.config.json",
        ]
    )
    for cand in candidates:
        if cand.is_file():
            data = read_json_file(cand)
            if data:
                return data
    return {}


def normalize_layer_boundaries(raw: Any) -> List[Dict[str, List[str]]]:
    """Normalizes BOTH dict-style and list-style layer_boundaries schemas into a uniform rule list."""
    rules: List[Dict[str, List[str]]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                src_segs = [str(s) for s in (item.get("source_path_contains") or []) if str(s)]
                forb = [str(f) for f in (item.get("forbidden_imports") or []) if str(f)]
                if src_segs and forb:
                    rules.append({"source_path_contains": src_segs, "forbidden_imports": forb})
    elif isinstance(raw, dict):
        domain_markers = [str(s) for s in (raw.get("domain_markers") or []) if str(s)]
        forb_domain = [str(f) for f in (raw.get("forbidden_domain_imports") or []) if str(f)]
        if domain_markers and forb_domain:
            rules.append({"source_path_contains": domain_markers, "forbidden_imports": forb_domain})
        if raw.get("source_path_contains") and raw.get("forbidden_imports"):
            rules.append(
                {
                    "source_path_contains": [str(s) for s in raw["source_path_contains"]],
                    "forbidden_imports": [str(f) for f in raw["forbidden_imports"]],
                }
            )
    return rules


def strip_csharp_comments(code: str) -> str:
    """Removes C# /* ... */ and // ... comments while preserving string literals safely."""
    pattern = re.compile(
        r'@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\r\n]*|/\*[\s\S]*?\*/'
    )

    def _repl(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.startswith("//") or tok.startswith("/*"):
            return " "
        return tok

    return pattern.sub(_repl, code)


def slugify_project_name(name: str) -> str:
    """Converts a project/directory name into a safe lowercase slug for MCP server names and sidecars."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug or "dotnet-app"


def discover_solution(repo_root: Path, cfg: Optional[Dict[str, Any]] = None) -> Optional[Path]:
    """Finds the primary .sln or .slnx file, preferring devsecops.config.json solution_path."""
    configured = str((cfg or {}).get("solution_path", "")).strip()
    if configured:
        p = repo_root / configured
        if p.is_file():
            return p
    for ext in ("*.sln", "*.slnx"):
        for cand in sorted(repo_root.rglob(ext)):
            if any(part in SKIP_DIRS for part in cand.parts):
                continue
            return cand
    return None
