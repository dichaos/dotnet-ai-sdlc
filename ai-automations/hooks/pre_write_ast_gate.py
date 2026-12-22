#!/usr/bin/env python3
"""Cross-Tool PreToolUse Lifecycle Hook: Physical Tree-Sitter AST Gatekeeper.

Intercepts `write_file` / `edit_file` (Antigravity) AND `Write` / `Edit` / `MultiEdit` (Claude Code)
BEFORE any C#, TypeScript/TSX, or banned config file touches disk.

Supported stdin JSON contracts:
  1. Antigravity PreToolUse: {"toolCall": {"name": "write_file"|"edit_file", "args": {...}}}
  2. Claude Code PreToolUse: {"tool_name": "Write"|"Edit"|"MultiEdit", "tool_input": {...}}

Outputs JSON on stdout:
  {"decision": "allow"}  or  {"decision": "deny", "reason": "<exact AST violation diagnostic>"}

Logs lightweight denial rule telemetry to `.agents/.metrics/ast-hook-denials.jsonl` for AI eval tuning.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parents[1] / "mcp"
ORCH_DIR = Path(__file__).resolve().parents[1] / "orchestration"
for _p in (MCP_DIR, ORCH_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ast_parser import audit_source_guardrails  # noqa: E402
from triad_guards import is_protected_harness_path  # noqa: E402

BANNED_CONFIG_SUFFIXES = ("tailwind.config.js", "postcss.config.js")
AUDITED_SOURCE_SUFFIXES = (".cs", ".ts", ".tsx")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _normalize_payload(payload: dict) -> tuple[str, dict]:
    """Accepts both Antigravity (`toolCall.name`/`args`) and Claude Code (`tool_name`/`tool_input`) payloads."""
    if "toolCall" in payload and isinstance(payload["toolCall"], dict):
        tc = payload["toolCall"]
        return str(tc.get("name", "")), dict(tc.get("args") or {})
    if "tool_name" in payload:
        name = str(payload.get("tool_name", ""))
        inp = dict(payload.get("tool_input") or {})
        mapped = {
            "Write": "write_file",
            "Edit": "edit_file",
            "MultiEdit": "edit_file",
        }.get(name, name)
        return mapped, inp
    return "", {}


def _apply_edit_args(existing: str, args: dict) -> tuple[bool, str]:
    """Applies Antigravity Edits[] / Target+Replacement OR Claude Code edits[] / old_string+new_string."""
    edits = args.get("Edits") or args.get("edits")
    if isinstance(edits, list) and edits:
        candidate = existing
        applied = False
        for item in edits:
            if not isinstance(item, dict):
                continue
            tgt = str(item.get("Target") or item.get("target") or item.get("old_string") or "")
            if "Replacement" in item:
                rep = str(item["Replacement"])
            elif "replacement" in item:
                rep = str(item["replacement"])
            else:
                rep = str(item.get("new_string", ""))
            if tgt:
                candidate = candidate.replace(tgt, rep)
                applied = True
        return applied, candidate

    target = str(args.get("Target") or args.get("target") or args.get("old_string") or "")
    if "Replacement" in args:
        replacement = str(args["Replacement"])
    elif "replacement" in args:
        replacement = str(args["replacement"])
    else:
        replacement = str(args.get("new_string", ""))
    if not target:
        return False, existing
    return True, existing.replace(target, replacement)


def _record_denial_metric(file_path: str, violations: list[str]) -> None:
    if os.environ.get("AI_SDLC_DISABLE_METRICS", "").strip().lower() in ("1", "true", "yes"):
        return
    try:
        metrics_dir = REPO_ROOT / ".agents" / ".metrics"
        metrics_dir.mkdir(parents=True, exist_ok=True)
        rules = [v.split(":", 1)[0].strip() for v in violations]
        rec = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "file": file_path,
            "rules": rules,
            "count": len(violations),
        }
        with (metrics_dir / "ast-hook-denials.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _to_repo_relative(file_path: str) -> str:
    norm = file_path.replace("\\", "/")
    try:
        p = Path(file_path)
        if p.is_absolute():
            return p.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except (OSError, ValueError):
        pass
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def evaluate_hook_payload(payload: dict) -> dict:
    tool_name, args = _normalize_payload(payload)

    file_path = str(args.get("Path") or args.get("path") or args.get("file_path") or "")
    norm_lower = file_path.replace("\\", "/").lower()

    if (
        tool_name in ("write_file", "edit_file")
        and file_path
        and os.environ.get("AI_SDLC_ALLOW_HARNESS_EDITS", "").strip().lower() not in ("1", "true", "yes")
    ):
        rel_path = _to_repo_relative(file_path)
        if is_protected_harness_path(rel_path):
            violation = (
                f"Protected Harness Violation: direct {tool_name} to guardrail/CI file '{rel_path}' is blocked. "
                "Set AI_SDLC_ALLOW_HARNESS_EDITS=1 only for human-approved infrastructure tickets."
            )
            _record_denial_metric(file_path, [violation])
            return {"decision": "deny", "reason": f"AST Pre-Write Hook Blocked Save:\n- {violation}"}

    is_source = norm_lower.endswith(AUDITED_SOURCE_SUFFIXES)
    is_banned_cfg = norm_lower.endswith(BANNED_CONFIG_SUFFIXES)
    if not is_source and not is_banned_cfg:
        return {"decision": "allow"}

    if tool_name == "write_file":
        content = str(args.get("Content") or args.get("content") or "")
        if args.get("Append") and Path(file_path).is_file():
            existing = Path(file_path).read_text(encoding="utf-8", errors="replace")
            candidate_code = existing + content
        else:
            candidate_code = content
    elif tool_name == "edit_file":
        p = Path(file_path)
        if not p.is_file():
            return {"decision": "allow"}
        existing = p.read_text(encoding="utf-8", errors="replace")
        applied, candidate_code = _apply_edit_args(existing, args)
        if not applied:
            return {"decision": "allow"}
    else:
        return {"decision": "allow"}

    report = audit_source_guardrails(file_path, candidate_code, repo_root=REPO_ROOT)
    if report["passed"]:
        return {"decision": "allow"}

    _record_denial_metric(file_path, report["violations"])
    reason = "AST Pre-Write Hook Blocked Save:\n- " + "\n- ".join(report["violations"])
    return {"decision": "deny", "reason": reason}


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"decision": "allow"}))
        return 0

    fail_open = os.environ.get("AI_SDLC_HOOK_FAIL_OPEN", "").strip().lower() in ("1", "true", "yes")
    try:
        payload = json.loads(raw)
        result = evaluate_hook_payload(payload)
    except Exception as exc:
        if fail_open:
            result = {"decision": "allow", "reason": f"AST hook fail-open due to error: {exc}"}
        else:
            result = {
                "decision": "deny",
                "reason": (
                    f"AST Pre-Write Hook failed closed due to runtime error: {exc}. "
                    "Ensure requirements.txt (tree-sitter) is installed in the hook Python environment."
                ),
            }

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
