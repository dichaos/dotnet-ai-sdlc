#!/usr/bin/env python3
"""Installer for IndieBuilder-AI-SDLC (.NET + Grafana/Loki Edition).

Installs the complete autonomous .NET AI-SDLC command center into any target repository:
  - .agents/ (9 custom subagents, 7 skills + references, always-on rule, OS-patched hooks.json)
  - GEMINI.md, AGENTS.md, .editorconfig, .semgrepignore, Directory.Build.props
  - ai-automations/ (Tree-Sitter AST parser, codebase-rag MCP, orchestration, workflows, RAG, observability)
  - deployments/ (master ci-gate.{sh,ps1}, static-analysis, security-checks, deploy, collate-report.py)
  - infrastructure/monitoring/ (Prometheus + Grafana + Loki + Grafana Alloy stack)
  - docs/ (architecture blueprints, ADRs, SETUP_DEPLOYMENT_PROMPT.md)
  - Auto-runs setup_deployment_env.py discovery to pre-populate devsecops.config.json & deploy.config.json
  - Registers `codebase-rag` in mcp_config.json (without overwriting existing MCP servers)
  - Optionally installs 3 isolated SRE scheduled automation sidecars (--install-sre-automation)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any, Dict, List

KIT_ROOT = Path(__file__).resolve().parent
SRC_ROOT = KIT_ROOT / "src"

ORCHESTRATION_DIR = SRC_ROOT / "orchestration"
if str(ORCHESTRATION_DIR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATION_DIR))

from setup_deployment_env import apply_configuration, discover_project_topology  # noqa: E402


IGNORE_PATTERNS = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store")


def _copy_tree(src: Path, dst: Path, overwrite: bool = True, copied: List[str] | None = None) -> None:
    if not src.exists():
        return
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", ".pytest_cache")]
        rel_dir = Path(root).relative_to(src)
        target_dir = dst / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname.endswith((".pyc", ".pyo")) or fname == ".DS_Store":
                continue
            src_file = Path(root) / fname
            dst_file = target_dir / fname
            if dst_file.exists() and not overwrite:
                continue
            shutil.copy2(src_file, dst_file)
            if dst_file.suffix in (".sh", ".py"):
                try:
                    dst_file.chmod(dst_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                except OSError:
                    pass
            if copied is not None:
                copied.append(dst_file.as_posix())


def _copy_file_if_allowed(src: Path, dst: Path, force: bool, copied: List[str]) -> None:
    if not src.is_file():
        return
    if dst.exists() and not force:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    copied.append(dst.as_posix())


def _patch_hooks_json(hooks_path: Path, python_exe: str, repo_root: Path) -> None:
    if not hooks_path.is_file():
        return
    raw = hooks_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    serialized = json.dumps(data, indent=2)
    # Replace generic python3 reference with caller's python interpreter if explicitly provided and portable
    hook_script = "ai-automations/hooks/pre_write_ast_gate.py"
    if "python3 ai-automations/hooks/pre_write_ast_gate.py" in serialized and python_exe:
        serialized = serialized.replace(
            "python3 ai-automations/hooks/pre_write_ast_gate.py",
            f'"{python_exe}" "{hook_script}"',
        )
    hooks_path.write_text(serialized + "\n", encoding="utf-8")


def _register_mcp_server(gemini_config_dir: Path, target_repo: Path, python_exe: str) -> Path:
    gemini_config_dir.mkdir(parents=True, exist_ok=True)
    mcp_cfg_path = gemini_config_dir / "mcp_config.json"
    existing: Dict[str, Any] = {}
    if mcp_cfg_path.is_file():
        try:
            loaded = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except json.JSONDecodeError:
            existing = {}

    servers = existing.setdefault("mcpServers", {})
    servers["codebase-rag"] = {
        "command": python_exe,
        "args": [(target_repo / "ai-automations" / "mcp" / "hybrid_rag_mcp.py").as_posix()],
        "env": {"REPO_ROOT": target_repo.as_posix()},
    }
    mcp_cfg_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return mcp_cfg_path


def _install_sre_sidecars(gemini_config_dir: Path, target_repo: Path) -> List[str]:
    auto_dir = gemini_config_dir / "automations"
    auto_dir.mkdir(parents=True, exist_ok=True)
    sidecars = [
        (
            "sre-anomaly-detector.json",
            {
                "name": "sre-anomaly-detector",
                "agent": "sre-anomaly-detector-agent",
                "schedule": "*/30 * * * *",
                "repoRoot": target_repo.as_posix(),
                "script": "ai-automations/orchestration/fetch_telemetry.py",
                "isolatedSession": True,
            },
        ),
        (
            "sre-error-log.json",
            {
                "name": "sre-error-log",
                "agent": "sre-error-log-agent",
                "schedule": "*/30 * * * *",
                "repoRoot": target_repo.as_posix(),
                "lokiQuery": '{app=~".+", level=~"error|critical|Error|Fatal"}',
                "isolatedSession": True,
            },
        ),
        (
            "sre-slow-query.json",
            {
                "name": "sre-slow-query",
                "agent": "sre-slow-query-agent",
                "schedule": "0 */2 * * *",
                "repoRoot": target_repo.as_posix(),
                "budgetMs": 250,
                "isolatedSession": True,
            },
        ),
    ]
    written: List[str] = []
    for fname, payload in sidecars:
        p = auto_dir / fname
        p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        written.append(p.as_posix())
    return written


def install_kit(
    target: Path,
    force_configs: bool = False,
    install_sre_automation: bool = False,
    gemini_config_dir: Path | None = None,
    auto_discover: bool = True,
    python_executable: str | None = None,
) -> Dict[str, Any]:
    target = target.resolve()
    target.mkdir(parents=True, exist_ok=True)
    eff_gemini = (gemini_config_dir or (Path.home() / ".gemini" / "config")).resolve()
    eff_python = python_executable or sys.executable

    copied: List[str] = []

    # 1. Antigravity .agents/ core (agents, skills, references, always-on rule, hooks.json, mcp_config.json)
    agents_dst = target / ".agents"
    _copy_tree(SRC_ROOT / "antigravity" / "agents", agents_dst / "agents", overwrite=True, copied=copied)
    _copy_tree(SRC_ROOT / "antigravity" / "skills", agents_dst / "skills", overwrite=True, copied=copied)
    _copy_tree(SRC_ROOT / "antigravity" / "rules", agents_dst / "rules", overwrite=True, copied=copied)
    _copy_file_if_allowed(SRC_ROOT / "antigravity" / "hooks.json", agents_dst / "hooks.json", force=True, copied=copied)
    _copy_file_if_allowed(SRC_ROOT / "antigravity" / "mcp_config.json", agents_dst / "mcp_config.json", force=force_configs, copied=copied)
    _patch_hooks_json(agents_dst / "hooks.json", eff_python, target)

    # 2. Root agent rules & .NET quality configs
    for root_name in ("GEMINI.md", "AGENTS.md"):
        _copy_file_if_allowed(SRC_ROOT / "antigravity" / root_name, target / root_name, force=force_configs, copied=copied)
    for cfg_name in (".editorconfig", ".semgrepignore", "Directory.Build.props"):
        _copy_file_if_allowed(SRC_ROOT / "config" / cfg_name, target / cfg_name, force=force_configs, copied=copied)

    # 3. ai-automations/ runtime (mcp, hooks, orchestration, scripts, workflows, rag, templates, observability, rules)
    ai_dst = target / "ai-automations"
    for sub in ("mcp", "hooks", "orchestration", "scripts", "workflows", "templates", "observability"):
        _copy_tree(SRC_ROOT / sub, ai_dst / sub, overwrite=True, copied=copied)

    _copy_tree(SRC_ROOT / "rag", ai_dst / "rag", overwrite=force_configs, copied=copied)
    _copy_tree(SRC_ROOT / "rules", ai_dst / "rules", overwrite=force_configs, copied=copied)
    _copy_tree(SRC_ROOT / "config" / "Logging", ai_dst / "templates" / "dotnet" / "Logging", overwrite=True, copied=copied)
    _copy_tree(SRC_ROOT / "dotnet-templates", ai_dst / "templates" / "dotnet", overwrite=True, copied=copied)

    # Crash-safe initial SRE checkpoint file in ai-automations/state/
    _copy_file_if_allowed(
        SRC_ROOT / "rag" / "sre-agent-state.json",
        ai_dst / "state" / "sre-agent-state.json",
        force=False,
        copied=copied,
    )

    # 4. Deployments & Infrastructure Observability
    _copy_tree(SRC_ROOT / "deployments", target / "deployments", overwrite=True, copied=copied)
    # Restore user deploy.config.json preservation when not --force-configs
    _copy_tree(SRC_ROOT / "observability", target / "infrastructure" / "monitoring", overwrite=force_configs, copied=copied)
    _copy_file_if_allowed(
        SRC_ROOT / "templates" / "pull-request-template.md",
        target / ".github" / "pull_request_template.md",
        force=force_configs,
        copied=copied,
    )
    _copy_file_if_allowed(
        SRC_ROOT / "templates" / "ci" / "github-actions-ci-gate.yml",
        target / ".github" / "workflows" / "ai-sdlc-ci-gate.yml",
        force=force_configs,
        copied=copied,
    )

    # 5. Documentation blueprints (preserve user PRD/backlog/existing ADRs unless --force-configs)
    _copy_tree(SRC_ROOT / "docs", target / "docs", overwrite=force_configs, copied=copied)

    # 6. Auto-discover .NET topology and populate devsecops.config.json & deploy.config.json
    discovery: Dict[str, Any] = {}
    written_cfg: Dict[str, str] = {}
    if auto_discover:
        discovery = discover_project_topology(target)
        written_cfg = apply_configuration(target, discovery)

    # 7. Register codebase-rag in Antigravity MCP config
    mcp_cfg_path = _register_mcp_server(eff_gemini, target, eff_python)

    # 8. Optional SRE sidecars
    sre_sidecars: List[str] = []
    if install_sre_automation:
        sre_sidecars = _install_sre_sidecars(eff_gemini, target)

    return {
        "status": "installed",
        "target": target.as_posix(),
        "files_copied_count": len(copied),
        "mcp_config_path": mcp_cfg_path.as_posix(),
        "sre_sidecars": sre_sidecars,
        "discovery": discovery,
        "configured_files": written_cfg,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Install IndieBuilder-AI-SDLC (.NET + Grafana/Loki Edition) into a target repo.")
    parser.add_argument("--target", type=Path, required=True, help="Target .NET repository path")
    parser.add_argument("--force-configs", action="store_true", help="Overwrite existing GEMINI.md, .editorconfig, docs, and rules configs")
    parser.add_argument("--install-sre-automation", action="store_true", help="Install 3 isolated SRE cron/sidecar manifests")
    parser.add_argument("--skip-auto-discover", action="store_true", help="Skip automatic .sln/.csproj topology discovery")
    parser.add_argument("--gemini-config-dir", type=Path, default=None, help="Override ~/.gemini/config directory")
    args = parser.parse_args()

    result = install_kit(
        target=args.target,
        force_configs=args.force_configs,
        install_sre_automation=args.install_sre_automation,
        gemini_config_dir=args.gemini_config_dir,
        auto_discover=not args.skip_auto_discover,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
