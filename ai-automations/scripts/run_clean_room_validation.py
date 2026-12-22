#!/usr/bin/env python3
"""Clean-Room Validator: Isolates validation from the coding agent's writable workspace.

Exports ONLY the candidate code patch (and untracked non-harness files) from the
agent's working tree into a fresh temporary checkout built from a trusted base ref
(so `.editorconfig`, `Directory.Build.props`, `deployments/`, and `ai-automations/`
always come from the trusted base unless `--allow-harness-edits` is explicitly set).

Optionally executes the validation command inside an ephemeral Docker container
(`--docker-image mcr.microsoft.com/dotnet/sdk:8.0`) for full OS/environment isolation.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

ORCH_DIR = Path(__file__).resolve().parents[1] / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import HARDENED_DOCKER_FLAGS  # noqa: E402
from triad_guards import is_protected_harness_path  # noqa: E402


def _git(args: List[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def collect_candidate_changes(repo_root: Path, base_ref: str = "HEAD") -> Dict[str, Any]:
    """Collects tracked diff patch and untracked files relative to `base_ref`."""
    diff_names = _git(["diff", "--name-only", base_ref], cwd=repo_root)
    if diff_names.returncode != 0:
        raise RuntimeError(f"git diff --name-only {base_ref} failed: {diff_names.stderr.strip()}")
    tracked_changed = [
        line.strip().replace("\\", "/")
        for line in diff_names.stdout.splitlines()
        if line.strip()
    ]

    untracked_proc = _git(["ls-files", "--others", "--exclude-standard"], cwd=repo_root)
    untracked = [
        line.strip().replace("\\", "/")
        for line in untracked_proc.stdout.splitlines()
        if line.strip()
    ]

    patch_proc = _git(["diff", "--binary", base_ref], cwd=repo_root)
    if patch_proc.returncode != 0:
        raise RuntimeError(f"git diff {base_ref} failed: {patch_proc.stderr.strip()}")

    return {
        "tracked_changed": tracked_changed,
        "untracked": untracked,
        "patch": patch_proc.stdout,
    }


def _export_trusted_base(repo_root: Path, base_ref: str, dest_dir: Path) -> None:
    """Materializes a clean, build-artifact-free git checkout of `base_ref` via local clone."""
    sha_proc = _git(["rev-parse", "--verify", f"{base_ref}^{{commit}}"], cwd=repo_root)
    if sha_proc.returncode != 0:
        raise RuntimeError(f"Unable to resolve git base ref '{base_ref}': {sha_proc.stderr.strip()}")
    base_sha = sha_proc.stdout.strip()

    clone_proc = subprocess.run(
        ["git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(repo_root), str(dest_dir)],
        capture_output=True,
        text=True,
    )
    if clone_proc.returncode != 0:
        raise RuntimeError(f"git clone clean-room base failed: {clone_proc.stderr.strip()}")

    co_proc = _git(["checkout", "--quiet", "--detach", base_sha], cwd=dest_dir)
    if co_proc.returncode != 0:
        raise RuntimeError(f"git checkout {base_sha} failed: {co_proc.stderr.strip()}")


def run_clean_room_validation(
    repo_root: Path,
    base_ref: str = "HEAD",
    validate_cmd: str = "bash deployments/ci-gate.sh --skip-deploy",
    allow_harness_edits: bool = False,
    docker_image: str = "",
) -> Dict[str, Any]:
    repo_root = repo_root.resolve()
    changes = collect_candidate_changes(repo_root, base_ref=base_ref)
    all_touched = sorted(set(changes["tracked_changed"] + changes["untracked"]))

    blocked_harness = [
        rel for rel in all_touched if is_protected_harness_path(rel) and not allow_harness_edits
    ]
    if blocked_harness:
        return {
            "passed": False,
            "base_ref": base_ref,
            "clean_room_mode": "docker" if docker_image else "temp-sandbox",
            "touched_files": all_touched,
            "blocked_harness_files": blocked_harness,
            "exit_code": 2,
            "error": (
                "Clean-Room Validator rejected candidate patch because it modifies protected harness files: "
                + ", ".join(blocked_harness)
            ),
        }

    with tempfile.TemporaryDirectory(prefix="dotnet-ai-sdlc-cleanroom-") as tmp:
        sandbox = Path(tmp) / "workspace"
        _export_trusted_base(repo_root, base_ref=base_ref, dest_dir=sandbox)

        # Apply tracked patch
        if changes["patch"].strip():
            patch_file = Path(tmp) / "candidate.patch"
            patch_file.write_text(changes["patch"], encoding="utf-8")
            ap = _git(["apply", "--whitespace=nowarn", str(patch_file)], cwd=sandbox)
            if ap.returncode != 0:
                return {
                    "passed": False,
                    "base_ref": base_ref,
                    "clean_room_mode": "docker" if docker_image else "temp-sandbox",
                    "touched_files": all_touched,
                    "blocked_harness_files": [],
                    "exit_code": ap.returncode,
                    "error": f"Failed to apply candidate patch in clean room: {ap.stderr.strip()}",
                }

        # Copy untracked candidate files (excluding local caches/metrics/reports)
        copied_untracked: List[str] = []
        for rel in changes["untracked"]:
            if rel.startswith((".agents/.cache/", ".agents/.metrics/", "deployments/reports/")):
                continue
            src = repo_root / rel
            if src.is_file():
                dst = sandbox / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                copied_untracked.append(rel)

        # Preserve Gate-1 lockfiles from source repo if present (locked prior to Dev Triad)
        for lock_rel in (".agents/triad-gate1.lock.json", ".agents/triad-gate1-plan.lock.json"):
            src_lock = repo_root / lock_rel
            if src_lock.is_file():
                dst_lock = sandbox / lock_rel
                dst_lock.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_lock, dst_lock)

        if docker_image:
            if not shutil.which("docker"):
                return {
                    "passed": False,
                    "base_ref": base_ref,
                    "clean_room_mode": "docker",
                    "touched_files": all_touched,
                    "blocked_harness_files": [],
                    "exit_code": 127,
                    "error": "Docker binary not found on PATH for --docker-image clean-room mode.",
                }
            cmd = [
                "docker",
                "run",
                "--rm",
                *HARDENED_DOCKER_FLAGS,
                "-v",
                f"{sandbox}:/work",
                "-w",
                "/work",
                docker_image,
                "bash",
                "-c",
                validate_cmd,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
        else:
            cmd_tokens = [tok.strip('"').strip("'") for tok in shlex.split(validate_cmd, posix=(os.name != "nt"))]
            proc = subprocess.run(cmd_tokens, cwd=sandbox, capture_output=True, text=True)

        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return {
            "passed": proc.returncode == 0,
            "base_ref": base_ref,
            "clean_room_mode": "docker" if docker_image else "temp-sandbox",
            "touched_files": all_touched,
            "copied_untracked": copied_untracked,
            "blocked_harness_files": [],
            "validate_cmd": validate_cmd,
            "exit_code": proc.returncode,
            "output_tail": combined[-2000:],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean-Room Validator for candidate agent changes.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--base-ref", type=str, default="HEAD", help="Trusted git base ref (default: HEAD)")
    parser.add_argument(
        "--validate-cmd",
        type=str,
        default="bash deployments/ci-gate.sh --skip-deploy",
        help="Validation command to run inside the clean room",
    )
    parser.add_argument("--allow-harness-edits", action="store_true")
    parser.add_argument("--docker-image", type=str, default="", help="Optional ephemeral container image")
    args = parser.parse_args()

    result = run_clean_room_validation(
        repo_root=args.repo_root,
        base_ref=args.base_ref,
        validate_cmd=args.validate_cmd,
        allow_harness_edits=args.allow_harness_edits,
        docker_image=args.docker_image,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
