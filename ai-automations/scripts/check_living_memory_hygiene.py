#!/usr/bin/env python3
"""Living Memory (`#ai-pin` / `#ai-ignore`) Hygiene Auditor.

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis`.
Checks `docs/decisions/` for:
  1. Duplicate active targets (contradictory/redundant rules)
  2. Stale active `#ai-pin` rules untouched beyond `--max-age-days` (default 180)
  3. Missing `Status:` metadata headers
  4. Total active Living Memory size exceeding `--max-total-chars` (default 12,000)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


def audit_living_memory(
    repo_root: Path,
    max_age_days: int = 180,
    max_total_chars: int = 12000,
    now_utc: datetime | None = None,
) -> Dict[str, Any]:
    decisions_dir = repo_root / "docs" / "decisions"
    now = now_utc or datetime.now(timezone.utc)

    if not decisions_dir.is_dir():
        return {
            "healthy": True,
            "active_count": 0,
            "superseded_count": 0,
            "total_active_chars": 0,
            "est_active_tokens": 0,
            "warnings": [],
        }

    active_count = 0
    superseded_count = 0
    total_active_chars = 0
    warnings: List[str] = []
    seen_targets: Dict[str, str] = {}

    for md in sorted(decisions_dir.glob("*.md")):
        if md.name.lower() == "readme.md":
            continue
        text = md.read_text(encoding="utf-8", errors="ignore")
        rel = md.relative_to(repo_root).as_posix()

        status_m = re.search(r"(?im)^\s*[-*]?\s*\**Status\**\s*:\s*([A-Za-z]+)", text)
        if not status_m:
            warnings.append(f"Missing Status metadata header in '{rel}' (expected 'Status: Active' or 'Superseded').")
            status = "active"
        else:
            status = status_m.group(1).strip().lower()

        if status == "superseded":
            superseded_count += 1
            continue

        active_count += 1
        total_active_chars += len(text)

        title_m = re.search(r"(?m)^#\s+(?:AI-PIN|AI-IGNORE)\s*:\s*(.+)$", text, re.IGNORECASE)
        target_key = (title_m.group(1).strip().lower() if title_m else md.stem.lower())
        if target_key in seen_targets:
            warnings.append(
                f"Duplicate active Living Memory target '{target_key}' in '{rel}' and '{seen_targets[target_key]}'. "
                "Mark the older one 'Status: Superseded'."
            )
        else:
            seen_targets[target_key] = rel

        rec_m = re.search(r"(?im)^\s*[-*]?\s*\**Recorded\**\s*:\s*(\d{4}-\d{2}-\d{2})", text)
        if rec_m:
            try:
                rec_dt = datetime.strptime(rec_m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                age_days = (now - rec_dt).days
                if age_days > max_age_days:
                    warnings.append(
                        f"Stale active Living Memory rule '{rel}' is {age_days} days old (> {max_age_days}d). "
                        "Review and either refresh or mark 'Status: Superseded'."
                    )
            except ValueError:
                pass

    if total_active_chars > max_total_chars:
        warnings.append(
            f"Active Living Memory budget exceeded ({total_active_chars} chars > {max_total_chars} max). "
            "Consolidate or supersede old #ai-pin rules to prevent prompt bloat."
        )

    return {
        "healthy": len(warnings) == 0,
        "active_count": active_count,
        "superseded_count": superseded_count,
        "total_active_chars": total_active_chars,
        "est_active_tokens": round(total_active_chars / 4.0, 1),
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Living Memory (#ai-pin / #ai-ignore) hygiene.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--max-age-days", type=int, default=180)
    parser.add_argument("--max-total-chars", type=int, default=12000)
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any hygiene warnings exist")
    args = parser.parse_args()

    res = audit_living_memory(
        args.repo_root,
        max_age_days=args.max_age_days,
        max_total_chars=args.max_total_chars,
    )
    print(json.dumps(res, indent=2))
    return 0 if (res["healthy"] or not args.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
