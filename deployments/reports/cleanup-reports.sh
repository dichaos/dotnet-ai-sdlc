#!/usr/bin/env bash
set -euo pipefail

# Prunes dated directories under deployments/reports/ while keeping the newest N folders.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KEEP_COUNT="${1:-10}"

if [ ! -d "$SCRIPT_DIR" ]; then
  exit 0
fi

idx=0
while IFS= read -r dir; do
  [ -z "$dir" ] && continue
  idx=$((idx + 1))
  if [ "$idx" -gt "$KEEP_COUNT" ]; then
    echo "[cleanup-reports] Removing old report archive: $dir"
    rm -rf "$dir"
  fi
done < <(find "$SCRIPT_DIR" -mindepth 1 -maxdepth 1 -type d | grep -E '/[0-9]{4}-[0-9]{2}-[0-9]{2}$' | sort -r || true)
