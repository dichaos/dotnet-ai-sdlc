#!/usr/bin/env python3
"""Installer, Multi-Project Bootstrapper & Upgrader for dotnet-ai-sdlc (.NET + Grafana/Loki/Tempo Edition).

Supports THREE workflows cleanly:
  1. New Project (Clone / GitHub Template):
       git clone https://github.com/dichaos/dotnet-ai-sdlc.git MyNewApp
       cd MyNewApp && python3 install.py --target . --install-sre-automation
     Bootstraps in-place (patches hooks.json, registers project-scoped `codebase-rag-<slug>` MCP,
     writes `.agents/.ai-sdlc-manifest.json`, installs SRE sidecars, and runs topology discovery)
     while leaving `src/` 100% empty for your .NET source code.

  2. Existing .NET Project:
       python3 dotnet-ai-sdlc/install.py --target /path/to/MyExistingRepo --install-sre-automation
     Copies framework assets cleanly without touching `src/`.

  3. Safe Framework Upgrade (`--upgrade`):
       python3 dotnet-ai-sdlc/install.py --target /path/to/MyExistingRepo --upgrade
     Refreshes kit-owned framework scripts, agents, skills, and workflows while preserving
     user-owned configs (`devsecops.config.json`, `deploy.config.json`, `docs/PRD.md`, `docs/adr/`,
     `docs/decisions/`, `ai-automations/rag/`, and `src/`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

KIT_VERSION = "2.1.0"
KIT_ROOT = Path(__file__).resolve().parent
ORCHESTRATION_DIR = KIT_ROOT / "ai-automations" / "orchestration"
if str(ORCHESTRATION_DIR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATION_DIR))

from ai_sdlc_common import slugify_project_name  # noqa: E402
from setup_deployment_env import apply_configuration, discover_project_topology  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    raw = hooks_path.read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    serialized = json.dumps(data, indent=2)
    if python_exe:
        for hook_script in (
            "ai-automations/hooks/pre_write_ast_gate.py",
            "ai-automations/hooks/pre_command_guard.py",
        ):
            for legacy_cmd in (
                f"python3 ../{hook_script}",
                f"python3 {hook_script}",
            ):
                if legacy_cmd in serialized:
                    serialized = serialized.replace(legacy_cmd, f'"{python_exe}" "{hook_script}"')
    hooks_path.write_text(serialized + "\n", encoding="utf-8")


def _patch_workspace_mcp_config(workspace_mcp_path: Path, target_repo: Path, python_exe: str, server_key: str) -> None:
    payload = {
        "mcpServers": {
            server_key: {
                "command": python_exe,
                "args": [(target_repo / "ai-automations" / "mcp" / "hybrid_rag_mcp.py").as_posix()],
                "env": {"REPO_ROOT": target_repo.as_posix()},
            }
        }
    }
    workspace_mcp_path.parent.mkdir(parents=True, exist_ok=True)
    workspace_mcp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _register_mcp_server(
    gemini_config_dir: Path,
    target_repo: Path,
    python_exe: str,
    mcp_server_name: str,
) -> Path:
    gemini_config_dir.mkdir(parents=True, exist_ok=True)
    mcp_cfg_path = gemini_config_dir / "mcp_config.json"
    existing: Dict[str, Any] = {}
    if mcp_cfg_path.is_file():
        try:
            loaded = json.loads(mcp_cfg_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                existing = loaded
        except json.JSONDecodeError:
            existing = {}

    servers = existing.setdefault("mcpServers", {})
    servers[mcp_server_name] = {
        "command": python_exe,
        "args": [(target_repo / "ai-automations" / "mcp" / "hybrid_rag_mcp.py").as_posix()],
        "env": {"REPO_ROOT": target_repo.as_posix()},
    }
    mcp_cfg_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return mcp_cfg_path


def _install_sre_sidecars(gemini_config_dir: Path, target_repo: Path, project_slug: str) -> List[str]:
    auto_dir = gemini_config_dir / "automations"
    auto_dir.mkdir(parents=True, exist_ok=True)
    sidecars = [
        (
            f"sre-anomaly-detector-{project_slug}.json",
            {
                "name": f"sre-anomaly-detector-{project_slug}",
                "agent": "sre-anomaly-detector-agent",
                "schedule": "*/30 * * * *",
                "repoRoot": target_repo.as_posix(),
                "script": "ai-automations/orchestration/fetch_telemetry.py",
                "isolatedSession": True,
            },
        ),
        (
            f"sre-error-log-{project_slug}.json",
            {
                "name": f"sre-error-log-{project_slug}",
                "agent": "sre-error-log-agent",
                "schedule": "*/30 * * * *",
                "repoRoot": target_repo.as_posix(),
                "lokiQuery": '{app=~".+", level=~"error|critical|Error|Fatal"}',
                "isolatedSession": True,
            },
        ),
        (
            f"sre-slow-query-{project_slug}.json",
            {
                "name": f"sre-slow-query-{project_slug}",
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


def _write_manifest(target: Path, copied_files: List[str], mcp_server_name: str, mode: str) -> Path:
    manifest_path = target / ".agents" / ".ai-sdlc-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    managed: Dict[str, str] = {}
    for raw_path in sorted(set(copied_files)):
        p = Path(raw_path)
        if p.is_file():
            try:
                rel = p.resolve().relative_to(target.resolve()).as_posix()
            except ValueError:
                rel = p.as_posix()
            managed[rel] = _sha256_file(p)

    payload = {
        "kit": "dotnet-ai-sdlc",
        "version": KIT_VERSION,
        "mode": mode,
        "installedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mcpServerName": mcp_server_name,
        "userOwnedPaths": [
            "src/",
            "docs/PRD.md",
            "docs/adr/",
            "docs/decisions/",
            "ai-automations/rules/devsecops.config.json",
            "deployments/deploy/deploy.config.json",
        ],
        "managedFilesCount": len(managed),
        "managedFilesSha256": managed,
    }
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def install_kit(
    target: Path,
    force_configs: bool = False,
    upgrade: bool = False,
    install_sre_automation: bool = False,
    gemini_config_dir: Path | None = None,
    auto_discover: bool = True,
    python_executable: str | None = None,
    mcp_server_name: str | None = None,
) -> Dict[str, Any]:
    target = target.resolve()
    target.mkdir(parents=True, exist_ok=True)
    eff_gemini = (gemini_config_dir or (Path.home() / ".gemini" / "config")).resolve()
    eff_python = python_executable or sys.executable
    in_place = target == KIT_ROOT.resolve()
    project_slug = slugify_project_name(target.name)
    eff_mcp_name = mcp_server_name or f"codebase-rag-{project_slug}"

    copied: List[str] = []

    if not in_place:
        # 1. Antigravity .agents/ framework files (always refreshed on install or --upgrade)
        agents_src = KIT_ROOT / ".agents"
        agents_dst = target / ".agents"
        _copy_tree(agents_src / "agents", agents_dst / "agents", overwrite=True, copied=copied)
        _copy_tree(agents_src / "skills", agents_dst / "skills", overwrite=True, copied=copied)
        _copy_tree(agents_src / "rules", agents_dst / "rules", overwrite=True, copied=copied)
        _copy_file_if_allowed(agents_src / "hooks.json", agents_dst / "hooks.json", force=True, copied=copied)

        # 2. Root agent rules & .NET/Python quality configs (preserved during --upgrade unless --force-configs)
        for root_name in ("GEMINI.md", "AGENTS.md", ".editorconfig", ".semgrepignore", "Directory.Build.props", "pyproject.toml"):
            _copy_file_if_allowed(KIT_ROOT / root_name, target / root_name, force=force_configs, copied=copied)
        if (KIT_ROOT / ".githooks").is_dir():
            _copy_tree(KIT_ROOT / ".githooks", target / ".githooks", overwrite=(force_configs or upgrade), copied=copied)

        # 3. ai-automations/ runtime (framework folders updated on --upgrade; user-owned rag/rules preserved)
        ai_src = KIT_ROOT / "ai-automations"
        ai_dst = target / "ai-automations"
        for sub in ("mcp", "hooks", "orchestration", "scripts", "workflows", "templates", "observability"):
            _copy_tree(ai_src / sub, ai_dst / sub, overwrite=True, copied=copied)
        _copy_tree(ai_src / "rag", ai_dst / "rag", overwrite=force_configs, copied=copied)
        _copy_tree(ai_src / "rules", ai_dst / "rules", overwrite=force_configs, copied=copied)
        _copy_file_if_allowed(
            ai_src / "state" / "sre-agent-state.json",
            ai_dst / "state" / "sre-agent-state.json",
            force=False,
            copied=copied,
        )

        # 4. Deployments (preserve user-owned deploy.config.json during --upgrade!)
        dep_cfg_dst = target / "deployments" / "deploy" / "deploy.config.json"
        saved_dep_cfg = dep_cfg_dst.read_text(encoding="utf-8") if (dep_cfg_dst.is_file() and not force_configs) else None
        _copy_tree(KIT_ROOT / "deployments", target / "deployments", overwrite=True, copied=copied)
        if saved_dep_cfg is not None:
            dep_cfg_dst.write_text(saved_dep_cfg, encoding="utf-8")

        _copy_file_if_allowed(
            KIT_ROOT / ".github" / "pull_request_template.md",
            target / ".github" / "pull_request_template.md",
            force=force_configs,
            copied=copied,
        )
        _copy_file_if_allowed(
            KIT_ROOT / ".github" / "workflows" / "ai-sdlc-ci-gate.yml",
            target / ".github" / "workflows" / "ai-sdlc-ci-gate.yml",
            force=(force_configs or upgrade),
            copied=copied,
        )
        _copy_tree(
            KIT_ROOT / "docs",
            target / "docs",
            overwrite=force_configs,
            copied=copied,
            skip_dirs=("__pycache__", ".git", "images"),
        )

    # Mirror observability assets to infrastructure/monitoring/ if absent (or on --force-configs)
    _copy_tree(
        KIT_ROOT / "ai-automations" / "observability",
        target / "infrastructure" / "monitoring",
        overwrite=force_configs,
        copied=copied,
    )

    # Patch hooks.json and workspace .agents/mcp_config.json with active Python interpreter
    _patch_hooks_json(target / ".agents" / "hooks.json", eff_python)
    _patch_workspace_mcp_config(target / ".agents" / "mcp_config.json", target, eff_python, eff_mcp_name)

    # Auto-discover .NET topology on fresh install (skip config rewrite during --upgrade unless requested)
    discovery: Dict[str, Any] = {}
    written_cfg: Dict[str, str] = {}
    if auto_discover and not upgrade:
        discovery = discover_project_topology(target)
        written_cfg = apply_configuration(target, discovery)

    # Register project-namespaced codebase-rag-<slug> in global Antigravity MCP config
    mcp_cfg_path = _register_mcp_server(eff_gemini, target, eff_python, eff_mcp_name)

    # Optional project-scoped SRE sidecars
    sre_sidecars: List[str] = []
    if install_sre_automation:
        sre_sidecars = _install_sre_sidecars(eff_gemini, target, project_slug)

    mode = "bootstrapped_in_place" if in_place else ("upgraded" if upgrade else "installed")
    manifest_path = _write_manifest(target, copied, eff_mcp_name, mode)

    return {
        "status": mode,
        "kit_version": KIT_VERSION,
        "target": target.as_posix(),
        "mcp_server_name": eff_mcp_name,
        "files_copied_count": len(copied),
        "manifest_path": manifest_path.as_posix(),
        "mcp_config_path": mcp_cfg_path.as_posix(),
        "sre_sidecars": sre_sidecars,
        "discovery": discovery,
        "configured_files": written_cfg,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Install, bootstrap, or upgrade dotnet-ai-sdlc (.NET + Grafana/Loki/Tempo Edition).")
    parser.add_argument("--target", type=Path, default=Path.cwd(), help="Target .NET repository path (use '.' when cloned directly)")
    parser.add_argument("--upgrade", action="store_true", help="Refresh kit-owned framework files while preserving user configs/docs")
    parser.add_argument("--force-configs", action="store_true", help="Overwrite existing GEMINI.md, .editorconfig, docs, and rules configs")
    parser.add_argument("--install-sre-automation", action="store_true", help="Install 3 project-scoped SRE cron/sidecar manifests")
    parser.add_argument("--skip-auto-discover", action="store_true", help="Skip automatic .sln/.csproj topology discovery")
    parser.add_argument("--mcp-server-name", default=None, help="Override project-scoped MCP server key (default: codebase-rag-<slug>)")
    parser.add_argument("--gemini-config-dir", type=Path, default=None, help="Override ~/.gemini/config directory")
    args = parser.parse_args()

    result = install_kit(
        target=args.target,
        force_configs=args.force_configs,
        upgrade=args.upgrade,
        install_sre_automation=args.install_sre_automation,
        gemini_config_dir=args.gemini_config_dir,
        auto_discover=not args.skip_auto_discover,
        mcp_server_name=args.mcp_server_name,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
