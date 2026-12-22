#!/usr/bin/env python3
"""Cross-Tool PreToolUse Lifecycle Hook: Shell Command Security & Harness Guard.

Intercepts `run_command` (Antigravity) AND `Bash` (Claude Code) BEFORE execution to close
the shell-bypass gap around `pre_write_ast_gate.py`:
  1. Blocks pipe-to-shell exfiltration/execution (`curl ... | bash`, `wget ... | sh`, `iex (iwr ...)`).
  2. Blocks secret file reads/exfiltration (`.env`, `~/.ssh/id_*`, private `.pem`/`.key`).
  3. Blocks git hook bypass (`git commit --no-verify`, `git push --no-verify`).
  4. Blocks direct shell edits/deletes of protected guardrail/evaluator files unless
     `AI_SDLC_ALLOW_HARNESS_EDITS=1` is explicitly set by a human.

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis`.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

ORCH_DIR = Path(__file__).resolve().parents[1] / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from triad_guards import PROTECTED_HARNESS_PATHS  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

_BLOCKED_COMMAND_RULES: Tuple[Tuple[str, re.Pattern[str], str], ...] = (
    (
        "pipe-to-shell",
        re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", re.IGNORECASE),
        "Piping remote curl/wget output directly into a shell is forbidden.",
    ),
    (
        "powershell-iex-download",
        re.compile(r"\b(?:iex|Invoke-Expression)\b[^\n]*(?:iwr|Invoke-WebRequest|DownloadString)", re.IGNORECASE),
        "Piping remote downloads into Invoke-Expression is forbidden.",
    ),
    (
        "git-no-verify",
        re.compile(r"\bgit\s+(?:commit|push|merge)\b[^\n]*--no-verify\b", re.IGNORECASE),
        "Bypassing git pre-commit/pre-push security hooks via --no-verify is forbidden.",
    ),
    (
        "secret-file-read",
        re.compile(
            r"\b(?:cat|head|tail|less|more|type|Get-Content|base64|curl|scp)\b[^\n]*(?:^|[\s'\"/\\])(?:\.env(?:\.local|\.prod)?|id_rsa|id_ed25519)(?:$|[\s'\"])",
            re.IGNORECASE,
        ),
        "Reading or exfiltrating .env or private SSH keys via shell command is forbidden.",
    ),
)

_SHELL_MUTATION_RE = re.compile(
    r"(?:>>?(?!&)|(?<!-)\b(?:tee|rm|mv|cp|truncate|chmod)\b|\bsed\s+-i\b|\bperl\s+-pi\b|\bgit\s+(?:checkout|restore)\b)",
    re.IGNORECASE,
)


def _normalize_command_payload(payload: dict) -> Tuple[str, str]:
    """Supports both Antigravity (`toolCall.args.CommandLine`) and Claude Code (`tool_input.command`)."""
    if "toolCall" in payload and isinstance(payload["toolCall"], dict):
        tc = payload["toolCall"]
        name = str(tc.get("name", ""))
        args = tc.get("args") or {}
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        return name, cmd
    if "tool_name" in payload:
        name = str(payload.get("tool_name", ""))
        inp = payload.get("tool_input") or {}
        cmd = str(inp.get("command") or inp.get("CommandLine") or "")
        return name, cmd
    return "", ""


def _check_protected_harness_mutation(cmd: str) -> List[str]:
    if os.environ.get("AI_SDLC_ALLOW_HARNESS_EDITS", "").strip().lower() in ("1", "true", "yes"):
        return []
    if not _SHELL_MUTATION_RE.search(cmd):
        return []
    norm_cmd = cmd.replace("\\", "/")
    hits: List[str] = []
    for protected in PROTECTED_HARNESS_PATHS:
        token = protected.rstrip("/")
        if token in norm_cmd:
            hits.append(
                f"Harness Shell-Bypass Violation: command attempts to mutate protected guardrail path '{protected}' via shell. "
                "Set AI_SDLC_ALLOW_HARNESS_EDITS=1 only for human-approved infrastructure tickets."
            )
    return hits


def _record_denial(cmd: str, reasons: List[str]) -> None:
    if os.environ.get("AI_SDLC_DISABLE_METRICS", "").strip().lower() in ("1", "true", "yes"):
        return
    try:
        mdir = REPO_ROOT / ".agents" / ".metrics"
        mdir.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "command_preview": cmd[:180],
            "rules": [r.split(":", 1)[0].strip() for r in reasons],
            "count": len(reasons),
        }
        with (mdir / "command-guard-denials.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def evaluate_command_payload(payload: dict) -> dict:
    tool_name, cmd = _normalize_command_payload(payload)
    if tool_name not in ("run_command", "Bash", "bash", "shell") or not cmd.strip():
        return {"decision": "allow"}

    violations: List[str] = []
    for rule_id, pat, msg in _BLOCKED_COMMAND_RULES:
        if pat.search(cmd):
            violations.append(f"Command Guard ({rule_id}): {msg}")

    violations.extend(_check_protected_harness_mutation(cmd))

    if not violations:
        return {"decision": "allow"}

    _record_denial(cmd, violations)
    return {
        "decision": "deny",
        "reason": "Pre-Command Security Guard Blocked Execution:\n- " + "\n- ".join(violations),
    }


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"decision": "allow"}))
        return 0

    fail_open = os.environ.get("AI_SDLC_HOOK_FAIL_OPEN", "").strip().lower() in ("1", "true", "yes")
    try:
        payload = json.loads(raw)
        result = evaluate_command_payload(payload)
    except Exception as exc:
        if fail_open:
            result = {"decision": "allow", "reason": f"Command guard fail-open due to error: {exc}"}
        else:
            result = {
                "decision": "deny",
                "reason": f"Pre-Command Security Guard failed closed on error: {exc}.",
            }

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
