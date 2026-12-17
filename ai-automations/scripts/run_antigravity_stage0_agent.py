#!/usr/bin/env python3
"""Stage-0 Pre-Deploy AI Dispatcher & Hybrid RAG Fallback Runner.

Reads `stage0_runner` from `ai-automations/rules/devsecops.config.json` (plus env overrides
`PRE_DEPLOY_<ROLE>_AGENT_CMD` / `AI_AGENT_CMD`) and runs either:
  - External headless AI CLI (`agy`, `claude`, `codex`, `gemini`, or custom command), OR
  - Local deterministic Hybrid RAG grounding (`HybridRagEngine` -> `codebase-rag`).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

MCP_DIR = Path(__file__).resolve().parents[1] / "mcp"
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

from hybrid_rag_mcp import HybridRagEngine  # noqa: E402


ROLE_ENV_VARS = {
    "docs": "PRE_DEPLOY_DOCS_AGENT_CMD",
    "sre": "PRE_DEPLOY_SRE_AGENT_CMD",
    "qa": "PRE_DEPLOY_QA_AGENT_CMD",
}


def resolve_stage0_runner(repo_root: Path, role: str) -> Tuple[str, str, bool]:
    """Returns (mode, custom_command, require_external_cli)."""
    env_role = os.environ.get(ROLE_ENV_VARS.get(role, ""), "").strip()
    env_global = os.environ.get("AI_AGENT_CMD", "").strip()
    if env_role:
        return "custom", env_role, False
    if env_global:
        return "custom", env_global, False

    cfg_path = repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            runner = cfg.get("stage0_runner") or {}
            mode = str(runner.get("mode", "auto")).strip().lower()
            cmd = str(runner.get("command", "")).strip()
            require_ext = bool(runner.get("require_external_cli", False))
            if mode == "custom" and cmd:
                return "custom", cmd, require_ext
            if mode in ("local-rag", "agy", "claude", "codex", "gemini"):
                return mode, "", require_ext
            if require_ext:
                for cli in ("agy", "claude", "codex", "gemini"):
                    if shutil.which(cli):
                        return cli, "", True
                return "missing-external", "", True
        except (OSError, json.JSONDecodeError):
            pass

    for cli in ("agy", "claude", "codex", "gemini"):
        if shutil.which(cli):
            return cli, "", False
    return "local-rag", "", False


def run_stage0_local_grounding(repo_root: Path, role: str, prompt_path: Path, report_path: Path) -> int:
    engine = HybridRagEngine(repo_root)
    query_map = {
        "docs": "architecture documentation adr backlog deployment",
        "sre": "grafana loki prometheus alert rules logging",
        "qa": "test pyramid unit integration architecture reqnroll bdd",
    }
    query = query_map.get(role, "architecture quality gate")
    hits = engine.search_hybrid(query, top_k=5)

    obs_dir = repo_root / "ai-automations" / "observability"
    has_grafana = (obs_dir / "grafana" / "provisioning" / "datasources" / "datasources.yml").is_file()
    has_loki = (obs_dir / "loki-config.yaml").is_file()

    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Stage 0 Local RAG Grounding ({role.upper()})",
        "- Runner mode: `local-rag` (deterministic `codebase-rag` fallback)",
        f"- Prompt input: `{prompt_path.as_posix()}`",
        f"- Grafana provisioning present: `{has_grafana}` | Loki config present: `{has_loki}`",
        "## Top Codebase RAG Matches",
    ]
    for hit in hits:
        lines.append(f"- `{hit['path']}` ({hit['category']}, rrf={hit.get('rrf_score', 0)})")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"role": role, "runner": "local-rag", "status": "ok", "matches": len(hits), "report": report_path.as_posix()}))
    return 0


def dispatch_stage0(repo_root: Path, role: str, prompt_path: Path, report_path: Path) -> int:
    mode, custom_cmd, require_ext = resolve_stage0_runner(repo_root, role)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    if mode == "missing-external":
        print("[FAILED] stage0_runner.require_external_cli=true, but no AI CLI (agy/claude/codex/gemini) is on PATH.", file=sys.stderr)
        return 1

    if mode == "custom" and custom_cmd:
        prompt_text = prompt_path.read_text(encoding="utf-8") if prompt_path.is_file() else ""
        proc = subprocess.run(shlex.split(custom_cmd), cwd=repo_root, input=prompt_text, capture_output=True, text=True)
        report_path.write_text(proc.stdout or proc.stderr, encoding="utf-8")
        if proc.returncode == 0:
            return 0
        if require_ext:
            return proc.returncode

    if mode in ("agy", "claude", "codex", "gemini") and shutil.which(mode):
        cli_args = {
            "agy": [mode, "run", "--file", str(prompt_path)],
            "claude": [mode, "-p", prompt_path.read_text(encoding="utf-8")],
            "codex": [mode, "exec", prompt_path.read_text(encoding="utf-8")],
            "gemini": [mode, "-p", prompt_path.read_text(encoding="utf-8")],
        }[mode]
        proc = subprocess.run(cli_args, cwd=repo_root, capture_output=True, text=True)
        if proc.returncode == 0:
            report_path.write_text(proc.stdout, encoding="utf-8")
            print(json.dumps({"role": role, "runner": mode, "status": "ok", "report": report_path.as_posix()}))
            return 0
        if require_ext:
            print(proc.stderr, file=sys.stderr)
            return proc.returncode

    return run_stage0_local_grounding(repo_root, role, prompt_path, report_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage 0 Pre-Deploy AI Agent Dispatcher & RAG Grounding Fallback.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--role", choices=["docs", "sre", "qa"], required=True)
    parser.add_argument("--prompt-file", type=Path, required=True)
    parser.add_argument("--report-file", type=Path, required=True)
    parser.add_argument("--dispatch", action="store_true", help="Dispatch configured stage0_runner before local-rag fallback.")
    args = parser.parse_args()

    if args.dispatch:
        return dispatch_stage0(args.repo_root, args.role, args.prompt_file, args.report_file)
    return run_stage0_local_grounding(args.repo_root, args.role, args.prompt_file, args.report_file)


if __name__ == "__main__":
    sys.exit(main())
