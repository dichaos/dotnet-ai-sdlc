#!/usr/bin/env python3
"""Shared utilities, schema validation, and pinned container versions for dotnet-ai-sdlc.

Single source of truth imported by orchestration, hook, static-analysis, security-check,
and reporting scripts to eliminate config drift, UTF-8 BOM crashes, and floating `:latest` tags.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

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
}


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
    """Normalizes both dict-style and list-style layer_boundaries into uniform rules.

    Supported formats:
      1) Dict (default devsecops.config.json):
         {"domain_markers": ["/Domain/", ".Domain/"], "forbidden_domain_imports": ["Npgsql", ...]}
      2) List of rules:
         [{"source_path_contains": ["/Domain/"], "forbidden_imports": ["Npgsql", ...]}]
    """
    rules: List[Dict[str, List[str]]] = []
    if isinstance(raw, dict):
        markers = [str(m) for m in (raw.get("domain_markers") or []) if str(m).strip()]
        forbidden = [str(f) for f in (raw.get("forbidden_domain_imports") or []) if str(f).strip()]
        if markers and forbidden:
            rules.append({"source_path_contains": markers, "forbidden_imports": forbidden})
        extra = raw.get("rules")
        if isinstance(extra, list):
            rules.extend(normalize_layer_boundaries(extra))
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            markers = [str(m) for m in (item.get("source_path_contains") or []) if str(m).strip()]
            forbidden = [str(f) for f in (item.get("forbidden_imports") or []) if str(f).strip()]
            if markers and forbidden:
                rules.append({"source_path_contains": markers, "forbidden_imports": forbidden})
    return rules


def discover_solution(repo_root: Path, cfg: Optional[Dict[str, Any]] = None) -> Optional[Path]:
    """Resolves configured solution_path or discovers the first .sln/.slnx in repo_root."""
    cfg = cfg if cfg is not None else load_devsecops_config(repo_root)
    configured = str(cfg.get("solution_path", "")).strip()
    if configured:
        cand = repo_root / configured
        if cand.is_file():
            return cand
    for pattern in ("*.sln", "*.slnx"):
        top = sorted(repo_root.glob(pattern))
        if top:
            return top[0]
        deep = [
            p
            for p in sorted(repo_root.rglob(pattern))
            if not any(part in SKIP_DIRS for part in p.parts)
        ]
        if deep:
            return deep[0]
    return None


def slugify_project_name(name: str) -> str:
    """Produces a clean lowercase slug for project-scoped MCP server keys."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "dotnet-app"


def strip_csharp_comments(code: str) -> str:
    """Removes single-line and block comments from C# source before regex heuristics."""
    without_block = re.sub(r"/\*.*?\*/", " ", code, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", without_block)
