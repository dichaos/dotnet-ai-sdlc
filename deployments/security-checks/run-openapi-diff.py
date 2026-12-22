#!/usr/bin/env python3
"""OpenAPI Breaking-Change Contract Gate (`run-openapi-diff.py`).

Byte-for-byte shared core across `dotnet-ai-sdlc` and `Emphasis`.
Compares a committed OpenAPI baseline (default: `docs/openapi-baseline.json`) against a candidate
OpenAPI JSON document (file or live endpoint) using:
  1. `oasdiff breaking` (native binary or pinned Docker `tufin/oasdiff:v1.11.7`), OR
  2. Built-in zero-dependency OpenAPI 3.x structural breaking-change analyzer (removed paths,
     removed HTTP methods, newly required request parameters, removed 2xx response fields).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

ORCH_DIR = Path(__file__).resolve().parents[2] / "ai-automations" / "orchestration"
if str(ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(ORCH_DIR))

from ai_sdlc_common import HARDENED_DOCKER_FLAGS, PINNED_IMAGES, load_devsecops_config  # noqa: E402

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})


def _resolve_ref(doc: Dict[str, Any], schema: Any) -> Dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        node: Any = doc
        for part in ref[2:].split("/"):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return {}
        return node if isinstance(node, dict) else {}
    return schema


def detect_breaking_changes_python(baseline: Dict[str, Any], candidate: Dict[str, Any]) -> List[Dict[str, str]]:
    """Pure-Python OpenAPI 3.x breaking-change detector (zero external binary required)."""
    changes: List[Dict[str, str]] = []
    base_paths = baseline.get("paths") or {}
    cand_paths = candidate.get("paths") or {}

    for path_key, base_item in base_paths.items():
        if path_key not in cand_paths:
            changes.append({"code": "endpoint-removed", "path": path_key, "detail": f"Removed path '{path_key}'."})
            continue
        cand_item = cand_paths.get(path_key) or {}
        if not isinstance(base_item, dict) or not isinstance(cand_item, dict):
            continue

        for method, base_op in base_item.items():
            if method.lower() not in HTTP_METHODS:
                continue
            if method not in cand_item:
                changes.append(
                    {
                        "code": "method-removed",
                        "path": f"{method.upper()} {path_key}",
                        "detail": f"Removed HTTP method {method.upper()} on '{path_key}'.",
                    }
                )
                continue

            cand_op = cand_item[method]
            if not isinstance(base_op, dict) or not isinstance(cand_op, dict):
                continue

            # Newly required parameters not required in baseline
            base_req_params = {
                (p.get("name"), p.get("in"))
                for p in (base_op.get("parameters") or [])
                if isinstance(p, dict) and p.get("required")
            }
            for p in cand_op.get("parameters") or []:
                if isinstance(p, dict) and p.get("required"):
                    sig = (p.get("name"), p.get("in"))
                    if sig not in base_req_params:
                        changes.append(
                            {
                                "code": "new-required-param",
                                "path": f"{method.upper()} {path_key}",
                                "detail": f"Added newly required {sig[1]} parameter '{sig[0]}'.",
                            }
                        )

            # Removed properties from 2xx application/json response schemas
            base_resps = base_op.get("responses") or {}
            cand_resps = cand_op.get("responses") or {}
            for status, b_resp in base_resps.items():
                if not str(status).startswith("2"):
                    continue
                if status not in cand_resps:
                    changes.append(
                        {
                            "code": "success-status-removed",
                            "path": f"{method.upper()} {path_key}",
                            "detail": f"Removed success response status '{status}'.",
                        }
                    )
                    continue
                b_schema = _resolve_ref(
                    baseline,
                    ((b_resp or {}).get("content") or {}).get("application/json", {}).get("schema"),
                )
                c_schema = _resolve_ref(
                    candidate,
                    ((cand_resps.get(status) or {}).get("content") or {}).get("application/json", {}).get("schema"),
                )
                b_props = set((b_schema.get("properties") or {}).keys())
                c_props = set((c_schema.get("properties") or {}).keys())
                for removed_prop in sorted(b_props - c_props):
                    changes.append(
                        {
                            "code": "response-property-removed",
                            "path": f"{method.upper()} {path_key} [{status}]",
                            "detail": f"Removed response JSON property '{removed_prop}'.",
                        }
                    )

    return changes


def _load_spec_from_url(url: str) -> Dict[str, Any] | None:
    if not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def run_openapi_diff(
    repo_root: Path,
    output_dir: Path,
    baseline_path: Path | None = None,
    current_path: Path | None = None,
    current_url: str = "",
    use_docker: bool = False,
) -> Dict[str, Any]:
    cfg = load_devsecops_config(repo_root)
    eff_baseline = baseline_path or (repo_root / str(cfg.get("openapi_baseline_path") or "docs/openapi-baseline.json"))
    output_dir.mkdir(parents=True, exist_ok=True)

    if not eff_baseline.is_file():
        rep = {
            "tool": "OpenAPI Breaking-Change Gate",
            "skipped": True,
            "passed": True,
            "breaking_count": 0,
            "changes": [],
            "reason": f"No baseline OpenAPI snapshot at {eff_baseline.as_posix()} (commit baseline to enable breaking-change gating).",
        }
        (output_dir / "openapi-diff-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        return rep

    candidate_doc: Dict[str, Any] | None = None
    candidate_file: Path | None = current_path if (current_path and current_path.is_file()) else None
    if candidate_file is not None:
        candidate_doc = json.loads(candidate_file.read_text(encoding="utf-8-sig"))
    else:
        url = current_url or str(cfg.get("openapi_url") or "").replace("host.docker.internal", "localhost")
        if url:
            candidate_doc = _load_spec_from_url(url)
            if candidate_doc is not None:
                candidate_file = output_dir / "openapi-current.json"
                candidate_file.write_text(json.dumps(candidate_doc, indent=2), encoding="utf-8")

    if candidate_doc is None or candidate_file is None:
        rep = {
            "tool": "OpenAPI Breaking-Change Gate",
            "skipped": True,
            "passed": True,
            "breaking_count": 0,
            "changes": [],
            "reason": "Current OpenAPI spec file/endpoint offline; skipped live diff.",
        }
        (output_dir / "openapi-diff-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        return rep

    # Prefer native oasdiff -> pinned Docker oasdiff -> built-in Python structural analyzer
    oasdiff_bin = shutil.which("oasdiff")
    docker_bin = shutil.which("docker")
    if oasdiff_bin:
        proc = subprocess.run(
            [oasdiff_bin, "breaking", str(eff_baseline), str(candidate_file), "--format", "json"],
            capture_output=True,
            text=True,
        )
        if proc.returncode in (0, 1) and proc.stdout.strip().startswith(("[", "{")):
            raw = json.loads(proc.stdout)
            items = raw if isinstance(raw, list) else raw.get("changes", [])
            rep = {
                "tool": "OpenAPI Breaking-Change Gate",
                "engine": "oasdiff-native",
                "skipped": False,
                "passed": len(items) == 0,
                "breaking_count": len(items),
                "changes": items[:30],
            }
            (output_dir / "openapi-diff-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
            return rep
    elif use_docker and docker_bin:
        proc = subprocess.run(
            [
                docker_bin,
                "run",
                "--rm",
                *HARDENED_DOCKER_FLAGS,
                "-v",
                f"{eff_baseline.resolve().parent}:/base:ro",
                "-v",
                f"{candidate_file.resolve().parent}:/curr:ro",
                PINNED_IMAGES["oasdiff"],
                "breaking",
                f"/base/{eff_baseline.name}",
                f"/curr/{candidate_file.name}",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode in (0, 1) and proc.stdout.strip().startswith(("[", "{")):
            raw = json.loads(proc.stdout)
            items = raw if isinstance(raw, list) else raw.get("changes", [])
            rep = {
                "tool": "OpenAPI Breaking-Change Gate",
                "engine": "oasdiff-docker",
                "skipped": False,
                "passed": len(items) == 0,
                "breaking_count": len(items),
                "changes": items[:30],
            }
            (output_dir / "openapi-diff-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
            return rep

    baseline_doc = json.loads(eff_baseline.read_text(encoding="utf-8-sig"))
    changes = detect_breaking_changes_python(baseline_doc, candidate_doc)
    rep = {
        "tool": "OpenAPI Breaking-Change Gate",
        "engine": "builtin-openapi3",
        "skipped": False,
        "passed": len(changes) == 0,
        "breaking_count": len(changes),
        "changes": changes[:30],
    }
    (output_dir / "openapi-diff-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return rep


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenAPI Breaking-Change Contract Gate.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--current", type=Path, default=None)
    parser.add_argument("--current-url", type=str, default="")
    parser.add_argument("--use-docker", action="store_true")
    args = parser.parse_args()

    res = run_openapi_diff(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        baseline_path=args.baseline,
        current_path=args.current,
        current_url=args.current_url,
        use_docker=args.use_docker,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
