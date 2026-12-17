#!/usr/bin/env python3
"""Installer & Bootstrapper for dotnet-ai-sdlc (.NET + Grafana/Loki Edition).

Supports TWO workflows cleanly:
  1. New Project (Clone / GitHub Template):
       git clone https://github.com/dichaos/dotnet-ai-sdlc.git MyNewApp
       cd MyNewApp && python3 install.py --target . --install-sre-automation
     Bootstraps in-place (patches hooks.json, registers codebase-rag MCP, installs SRE sidecars,
     and runs topology discovery) while leaving `src/` 100% empty for your .NET source code.

  2. Existing .NET Project:
       python3 dotnet-ai-sdlc/install.py --target /path/to/MyExistingRepo --install-sre-automation
     Copies .agents/, GEMINI.md, AGENTS.md, .editorconfig, .semgrepignore, Directory.Build.props,
     ai-automations/, deployments/, infrastructure/monitoring/, docs/, and .github/ cleanly into
     the target repo without touching its `src/` folder.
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
ORCHESTRATION_DIR = KIT_ROOT / "ai-automations" / "orchestration"
if str(ORCHESTRATION_DIR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATION_DIR))

from setup_deployment_env import apply_configuration, discover_project_topology  # noqa: E402


def _copy_tree(
    src: Path,
    dst: Path,
    overwrite: bool = True,
    copied: List[str] | None = None,
    skip_dirs: tuple[str, ...] = ("__pycache__", ".git", ".pytest_cache"),
) -> None:
    if not src.exists() or src.resolve() == dst.resolve():
        return
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        rel_dir = Path(root).relative_to(src)
        target_dir = dst / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname.endswith((".pyc", ".pyo")) or fname == ".DS_Store":
                continue
            src_file = Path(root) / fname
            dst_file = target_dir / fname
            if src_file.resolve() == dst_file.resolve():
                continue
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
    if dst.exists() and (src.resolve() == dst.resolve() or not force):
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    copied.append(dst.as_posix())


def _patch_hooks_json(hooks_path: Path, python_exe: str) -> None:
    if not hooks_path.is_file():
        return
    raw = hooks_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    serialized = json.dumps(data, indent=2)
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
    in_place = target == KIT_ROOT.resolve()

    copied: List[str] = []

    if not in_place:
        # 1. Antigravity .agents/ core
        agents_src = KIT_ROOT / ".agents"
        agents_dst = target / ".agents"
        _copy_tree(agents_src / "agents", agents_dst / "agents", overwrite=True, copied=copied)
        _copy_tree(agents_src / "skills", agents_dst / "skills", overwrite=True, copied=copied)
        _copy_tree(agents_src / "rules", agents_dst / "rules", overwrite=True, copied=copied)
        _copy_file_if_allowed(agents_src / "hooks.json", agents_dst / "hooks.json", force=True, copied=copied)
        _copy_file_if_allowed(agents_src / "mcp_config.json", agents_dst / "mcp_config.json", force=force_configs, copied=copied)

        # 2. Root agent rules & .NET quality configs
        for root_name in ("GEMINI.md", "AGENTS.md", ".editorconfig", ".semgrepignore", "Directory.Build.props"):
            _copy_file_if_allowed(KIT_ROOT / root_name, target / root_name, force=force_configs, copied=copied)

        # 3. ai-automations/ runtime (omit kit self-tests when installing into another project)
        ai_src = KIT_ROOT / "ai-automations"
        ai_dst = target / "ai-automations"
        for sub in ("mcp", "hooks", "orchestration", "scripts", "workflows", "templates", "observability"):
            _copy_tree(ai_src / sub, ai_dst / sub, overwrite=True, copied=copied)
        _copy_tree(ai_src / "rag", ai_dst / "rag", overwrite=force_configs, copied=copied)
        _copy_tree(ai_src / "rules", ai_dst / "rules", overwrite=force_configs, copied=copied)
        _copy_file_if_allowed(
            ai_src / "rag" / "sre-agent-state.json",
            ai_dst / "state" / "sre-agent-state.json",
            force=False,
            copied=copied,
        )

        # 4. Deployments, GitHub workflows & Docs (skip docs/images README banners)
        _copy_tree(KIT_ROOT / "deployments", target / "deployments", overwrite=True, copied=copied)
        _copy_file_if_allowed(
            KIT_ROOT / ".github" / "pull_request_template.md",
            target / ".github" / "pull_request_template.md",
            force=force_configs,
            copied=copied,
        )
        _copy_file_if_allowed(
            KIT_ROOT / ".github" / "workflows" / "ai-sdlc-ci-gate.yml",
            target / ".github" / "workflows" / "ai-sdlc-ci-gate.yml",
            force=force_configs,
            copied=copied,
        )
        _copy_tree(
            KIT_ROOT / "docs",
            target / "docs",
            overwrite=force_configs,
            copied=copied,
            skip_dirs=("__pycache__", ".git", "images"),
        )

    # Mirror observability assets to infrastructure/monitoring/ if absent
    _copy_tree(
        KIT_ROOT / "ai-automations" / "observability",
        target / "infrastructure" / "monitoring",
        overwrite=force_configs,
        copied=copied,
    )

    # Patch hooks.json with active Python interpreter
    _patch_hooks_json(target / ".agents" / "hooks.json", eff_python)

    # Auto-discover .NET topology and populate devsecops.config.json & deploy.config.json
    discovery: Dict[str, Any] = {}
    written_cfg: Dict[str, str] = {}
    if auto_discover:
        discovery = discover_project_topology(target)
        written_cfg = apply_configuration(target, discovery)

    # Register codebase-rag in Antigravity MCP config
    mcp_cfg_path = _register_mcp_server(eff_gemini, target, eff_python)

    # Optional SRE sidecars
    sre_sidecars: List[str] = []
    if install_sre_automation:
        sre_sidecars = _install_sre_sidecars(eff_gemini, target)

    return {
        "status": "bootstrapped_in_place" if in_place else "installed",
        "target": target.as_posix(),
        "files_copied_count": len(copied),
        "mcp_config_path": mcp_cfg_path.as_posix(),
        "sre_sidecars": sre_sidecars,
        "discovery": discovery,
        "configured_files": written_cfg,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Install or bootstrap dotnet-ai-sdlc (.NET + Grafana/Loki Edition).")
    parser.add_argument("--target", type=Path, default=Path.cwd(), help="Target .NET repository path (use '.' when cloned directly)")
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
