#!/usr/bin/env python3
"""Regression tests covering Principal-level P0/P1/P2 hardening fixes across QA, DevOps, SecOps & Architecture."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
SRC_MCP = KIT_ROOT / "ai-automations" / "mcp"
SRC_ORCH = KIT_ROOT / "ai-automations" / "orchestration"
SRC_HOOKS = KIT_ROOT / "ai-automations" / "hooks"
SRC_SCRIPTS = KIT_ROOT / "ai-automations" / "scripts"
SRC_DEP = KIT_ROOT / "deployments"

for p in (SRC_MCP, SRC_ORCH, SRC_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ast_parser  # noqa: E402
from ai_sdlc_common import PINNED_IMAGES, normalize_layer_boundaries  # noqa: E402
from triad_evaluator import lock_pyramid_plan, run_evaluation  # noqa: E402


def _load_mod(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check_cov_mod = _load_mod("check_coverage_hardening", SRC_DEP / "static-analysis" / "check-coverage.py")
lic_mod = _load_mod("run_license_hardening", SRC_DEP / "security-checks" / "run-license-check.py")
oss_mod = _load_mod("run_oss_hardening", SRC_DEP / "security-checks" / "run-oss-security-tools.py")
report_mod = _load_mod("collate_report_hardening", SRC_DEP / "reports" / "collate-report.py")


class TestPrincipalHardening(unittest.TestCase):
    def test_pre_write_hook_blocks_multi_edit_edits_array_and_fails_closed(self) -> None:
        hook_script = SRC_HOOKS / "pre_write_ast_gate.py"
        with tempfile.TemporaryDirectory() as tmp:
            cs_file = Path(tmp) / "Order.cs"
            cs_file.write_text("namespace Demo;\npublic class Order {}\n", encoding="utf-8")
            payload = {
                "toolCall": {
                    "name": "edit_file",
                    "args": {
                        "Path": str(cs_file),
                        "Edits": [
                            {"Target": "public class Order {}", "Replacement": "public class Order {}\npublic class SecondType {}"}
                        ],
                    },
                }
            }
            proc = subprocess.run(
                [sys.executable, str(hook_script)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0)
            res = json.loads(proc.stdout)
            self.assertEqual(res["decision"], "deny")
            self.assertIn("SA1402", res["reason"])

        # Malformed JSON must fail closed by default
        bad_proc = subprocess.run(
            [sys.executable, str(hook_script)],
            input="{malformed-json",
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(bad_proc.returncode, 0)
        self.assertEqual(json.loads(bad_proc.stdout)["decision"], "deny")

    def test_ast_parser_dict_layer_boundaries_and_interface_dbcontext_not_false_positive(self) -> None:
        # Dict schema from repo's devsecops.config.json must block Npgsql & Dapper in Domain
        code_npgsql = "using Npgsql;\nnamespace Demo.Domain;\npublic class Order {}\n"
        res_domain = ast_parser.audit_source_guardrails("src/Demo.Domain/Order.cs", code_npgsql, repo_root=KIT_ROOT)
        self.assertFalse(res_domain["passed"], res_domain)
        self.assertTrue(any("Npgsql" in v for v in res_domain["violations"]))

        # Controller injecting interface IReadDbContext must PASS (no false positive!)
        code_iface = (
            "namespace Demo.Api.Controllers;\n"
            "public sealed class OrdersController\n"
            "{\n"
            "    // Never inject concrete AppDbContext directly\n"
            "    private readonly IReadDbContext _readDb;\n"
            "    public OrdersController(IReadDbContext readDb) => _readDb = readDb;\n"
            "}\n"
        )
        res_iface = ast_parser.audit_source_guardrails("src/Demo.Api/Controllers/OrdersController.cs", code_iface, repo_root=KIT_ROOT)
        self.assertTrue(res_iface["passed"], res_iface)

        # Missing tree-sitter must fail closed instead of silently returning passed=True
        with mock.patch.object(ast_parser, "HAS_TREE_SITTER", False):
            res_missing = ast_parser.audit_source_guardrails("src/Demo/Order.cs", "public class Order {}", repo_root=KIT_ROOT)
            self.assertFalse(res_missing["passed"])
            self.assertTrue(any("AST Engine Unavailable" in v for v in res_missing["violations"]))

        self.assertEqual(
            len(normalize_layer_boundaries({"domain_markers": ["/Domain/"], "forbidden_domain_imports": ["Dapper"]})),
            1,
        )

    def test_triad_evaluator_ignores_skipped_commented_tests_and_enforces_pyramid_shape_and_locks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests_dir = root / "tests"
            tests_dir.mkdir(parents=True)
            unit_file = tests_dir / "OrderUnitTests.cs"
            bdd_file = tests_dir / "Order.feature"

            # Commented-out [Fact] and [Fact(Skip="...")] must NOT count!
            unit_file.write_text(
                '// [Fact] public void CommentedOut() {}\n'
                '[Fact(Skip = "todo")] public void SkippedTest() {}\n'
                '[Fact] public void RealUnitTest() {}\n',
                encoding="utf-8",
            )
            bdd_file.write_text(
                "Feature: Orders\n"
                "  Scenario: One\n    Given a\n"
                "  Scenario: Two\n    Given b\n",
                encoding="utf-8",
            )
            plan = {
                "unit": {"required": True, "min_tests": 1, "target_files": ["tests/OrderUnitTests.cs"], "na_reason": ""},
                "integration": {"required": False, "min_tests": 0, "target_files": [], "na_reason": "Pure domain"},
                "architecture": {"required": False, "min_tests": 0, "target_files": [], "na_reason": "No new assembly"},
                "bdd": {"required": True, "min_tests": 2, "target_files": ["tests/Order.feature"], "na_reason": ""},
            }
            plan_path = root / "plan.json"
            lock_path = root / ".agents" / "triad-gate1-plan.lock.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            lock_pyramid_plan(plan_path, lock_path)

            # Only 1 active unit test vs 2 BDD scenarios -> inverted pyramid must fail!
            rep_inv = run_evaluation(root, plan_lock_path=lock_path, explicit_files=[])
            self.assertFalse(rep_inv["pyramid_passed"])
            self.assertEqual(rep_inv["pyramid_details"]["unit"]["found_tests"], 1)
            self.assertTrue(any("Inverted pyramid" in v for v in rep_inv["violations"]))

            # Missing lockfiles with require_locks=True must fail closed
            rep_missing_lock = run_evaluation(root, explicit_files=[], require_locks=True)
            self.assertFalse(rep_missing_lock["gate1_integrity_passed"])
            self.assertFalse(rep_missing_lock["all_green"])

    def test_coverage_branch_threshold_and_empty_assemblies_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_path = root / "coverage.cobertura.xml"
            out_path = root / "coverage-summary.json"
            xml_path.write_text(
                """<coverage>
  <packages>
    <package name="Demo.Core">
      <classes>
        <class name="Calc" filename="Calc.cs">
          <lines>
            <line number="1" hits="1" branch="true" condition-coverage="50% (1/2)"/>
            <line number="2" hits="1" branch="false"/>
          </lines>
        </class>
      </classes>
    </package>
  </packages>
</coverage>""",
                encoding="utf-8",
            )
            res = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=90.0, min_branch_pct=80.0)
            self.assertFalse(res["passed"])
            self.assertEqual(res["overall_line_coverage_pct"], 100.0)
            self.assertEqual(res["overall_branch_coverage_pct"], 50.0)
            self.assertEqual(res["failing_assemblies"], ["Demo.Core"])

            # All assemblies excluded -> must fail closed (no vacuous pass)
            res_empty = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=90.0, exclude_patterns=["*"])
            self.assertFalse(res_empty["passed"])
            self.assertIn("vacuous", res_empty["error"].lower())

    def test_collate_report_blocks_zero_tests_handles_utf8_bom_and_emits_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "deployments" / "reports" / "2026-12-17"
            rep_dir.mkdir(parents=True)
            # Zero tests -> must FAIL release gate
            html_zero = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="ZeroTestApp")).read_text(encoding="utf-8")
            self.assertIn("Release Gate: FAILED", html_zero)
            self.assertIn("No automated tests executed", html_zero)

            # Write UTF-8 BOM JSON (simulating Windows PowerShell 5.1 Out-File -Encoding utf8)
            (rep_dir / "unittest-results.json").write_bytes(
                b"\xef\xbb\xbf" + json.dumps({"total": 3, "passed": 3, "failed": 0, "errors": 0, "skipped": 0, "duration_seconds": 0.1, "cases": []}).encode("utf-8")
            )
            html_ok = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="BomSafeApp")).read_text(encoding="utf-8")
            self.assertIn("Release Gate: PASSED", html_ok)
            self.assertIn("Tempo", html_ok)
            self.assertTrue((rep_dir / "release-summary.md").is_file())

    def test_transitive_sbom_and_npm_lockfile_copyleft_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            (out / "sbom.cdx.json").write_text(
                json.dumps(
                    {
                        "bomFormat": "CycloneDX",
                        "specVersion": "1.5",
                        "components": [
                            {"name": "TransitiveGplLib", "version": "2.1.0", "purl": "pkg:nuget/TransitiveGplLib@2.1.0", "licenses": [{"license": {"id": "GPL-3.0-only"}}]},
                            {"name": "SafeMitLib", "version": "1.0.0", "purl": "pkg:nuget/SafeMitLib@1.0.0", "licenses": [{"license": {"id": "MIT"}}]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            rep = lic_mod.run_license_audit(root, out)
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["forbidden_copyleft_count"], 1)
            self.assertIn("sbom", rep["transitive_sources_used"])

    def test_oss_tools_pinned_images_and_strict_ci_fail_closed(self) -> None:
        for tool_key, image in PINNED_IMAGES.items():
            self.assertNotIn(":latest", image, f"Floating :latest tag forbidden for {tool_key}: {image}")
            self.assertIn(":", image, f"Image must have explicit version tag for {tool_key}: {image}")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("shutil.which", return_value=None):
                res = oss_mod.run_gitleaks(Path(tmp), use_docker=False, strict_ci=True)
                self.assertFalse(res["passed"])
                self.assertIn("strict CI", res["error"])

    def test_repo_hardening_invariants_across_configs_and_deploy(self) -> None:
        # 1. hooks.json has no broken ../ path
        hooks = (KIT_ROOT / ".agents" / "hooks.json").read_text(encoding="utf-8")
        self.assertIn("ai-automations/hooks/pre_write_ast_gate.py", hooks)
        self.assertNotIn("../ai-automations", hooks)

        # 2. Directory.Build.props enforces SOLID + IDisposable + NuGet lockfiles
        props = (KIT_ROOT / "Directory.Build.props").read_text(encoding="utf-8")
        for active_rule in ("CA1001", "CA1501", "CA1502", "CA1506"):
            self.assertNotIn(f";{active_rule}", props, f"{active_rule} must NOT be suppressed in Directory.Build.props")
        self.assertIn("<RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>", props)

        # 3. .semgrepignore does not blind Semgrep to collate-report.py
        sg_ignore = (KIT_ROOT / ".semgrepignore").read_text(encoding="utf-8")
        self.assertNotIn("\ndeployments/reports/\n", sg_ignore)
        self.assertIn("deployments/reports/20*/", sg_ignore)

        # 4. Loki compactor retention enabled + observability binds 127.0.0.1 + Tempo configured
        loki_cfg = (KIT_ROOT / "ai-automations" / "observability" / "loki-config.yaml").read_text(encoding="utf-8")
        self.assertIn("retention_enabled: true", loki_cfg)
        obs_compose = (KIT_ROOT / "ai-automations" / "observability" / "docker-compose.observability.yml").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1", obs_compose)
        self.assertIn("grafana/tempo:", obs_compose)
        self.assertIn("prometheus_data:/prometheus", obs_compose)

        # 5. deploy.sh excludes .env* and quotes SSH args cleanly
        deploy_sh = (KIT_ROOT / "deployments" / "deploy" / "deploy.sh").read_text(encoding="utf-8")
        self.assertIn('--exclude ".env"', deploy_sh)
        self.assertIn('--exclude ".env.*"', deploy_sh)
        self.assertIn("printf '%q'", deploy_sh)

        # 6. No duplicate sre-agent-state.json under rag/
        self.assertFalse((KIT_ROOT / "ai-automations" / "rag" / "sre-agent-state.json").exists())
        self.assertTrue((KIT_ROOT / "ai-automations" / "state" / "sre-agent-state.json").is_file())

        # 7. Deduplicated always-on rules stay compact (< 6,500 chars total vs 14,573 before optimization)
        always_on_chars = sum(
            (KIT_ROOT / rel).stat().st_size
            for rel in ("GEMINI.md", "AGENTS.md", ".agents/rules/mandatory-ai-sdlc.md")
        )
        self.assertLess(always_on_chars, 6500, f"Always-on rules regressed in token size: {always_on_chars} chars")

        # 8. Every script path referenced inside GitHub Actions workflows must exist on disk
        import re as _re

        wf_text = (KIT_ROOT / ".github" / "workflows" / "ai-sdlc-ci-gate.yml").read_text(encoding="utf-8")
        for script_rel in _re.findall(r"(?:ai-automations|deployments)/[A-Za-z0-9_./-]+\.(?:py|sh|ps1)", wf_text):
            self.assertTrue((KIT_ROOT / script_rel).is_file(), f"Workflow references missing script: {script_rel}")

    def test_claude_code_pre_tool_use_hook_compatibility(self) -> None:
        hook_script = SRC_HOOKS / "pre_write_ast_gate.py"
        # Claude Code Write payload violating SA1402
        cc_write = {
            "tool_name": "Write",
            "tool_input": {
                "file_path": "src/Demo/TwoClasses.cs",
                "content": "public class One {}\npublic class Two {}\n",
            },
        }
        proc = subprocess.run(
            [sys.executable, str(hook_script)],
            input=json.dumps(cc_write),
            capture_output=True,
            text=True,
            env={**__import__("os").environ, "AI_SDLC_DISABLE_METRICS": "1"},
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["decision"], "deny")

        # Claude Code Edit payload (old_string / new_string) introducing a second type
        with tempfile.TemporaryDirectory() as tmp:
            cs_file = Path(tmp) / "Order.cs"
            cs_file.write_text("namespace Demo;\npublic class Order {}\n", encoding="utf-8")
            cc_edit = {
                "tool_name": "Edit",
                "tool_input": {
                    "file_path": str(cs_file),
                    "old_string": "public class Order {}",
                    "new_string": "public class Order {}\npublic class SneakyExtra {}",
                },
            }
            proc2 = subprocess.run(
                [sys.executable, str(hook_script)],
                input=json.dumps(cc_edit),
                capture_output=True,
                text=True,
                env={**__import__("os").environ, "AI_SDLC_DISABLE_METRICS": "1"},
                timeout=15,
            )
            self.assertEqual(proc2.returncode, 0)
            self.assertEqual(json.loads(proc2.stdout)["decision"], "deny")

    def test_progressive_rag_bundle_disk_cache_and_compact_diagnostics(self) -> None:
        import hybrid_rag_mcp as rag_mod  # noqa: E402
        from triad_evaluator import extract_compact_diagnostics  # noqa: E402
        import agent_metrics_summary as metrics_mod  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "docs").mkdir(parents=True)
            (repo / "GEMINI.md").write_text("# Always-on contract should not duplicate in RAG\n", encoding="utf-8")
            (repo / "docs" / "PRD.md").write_text(
                "## Billing Rules\n" + ("Use decimal precision for all invoices. " * 40),
                encoding="utf-8",
            )
            engine = rag_mod.HybridRagEngine(repo)
            self.assertTrue((repo / ".agents" / ".cache" / "rag-chunks.json").is_file())
            self.assertFalse(any(c.rel_path == "GEMINI.md" for c in engine.chunks))

            old_engine = rag_mod.ENGINE
            try:
                rag_mod.ENGINE = engine
                summary_raw = json.loads(rag_mod.search_hybrid_rag("Billing decimal invoices", mode="summary", max_chars=900))
                self.assertGreaterEqual(summary_raw["returned"], 1)
                first_id = summary_raw["results"][0]["id"]
                self.assertIn("snippet", summary_raw["results"][0])
                self.assertIn("get_chunk", summary_raw["results"][0]["snippet"])

                full_chunk = json.loads(rag_mod.get_chunk(first_id))
                self.assertIn("decimal precision", full_chunk["content"])

                bundle = json.loads(rag_mod.get_feature_context_bundle("Billing decimal invoices", pattern_types=["ef-entity"]))
                self.assertGreaterEqual(len(bundle["prd_hits"]), 1)
                self.assertEqual(len(bundle["exemplars"]), 1)
            finally:
                rag_mod.ENGINE = old_engine

            # Error-first diagnostic compression extracts root-cause CS error cleanly under 1600 chars
            noisy_build = (
                "Determining projects to restore...\n"
                "src/App/Order.cs(42,13): error CS0103: The name 'Total' does not exist in the current context\n"
                + ("  Some verbose MSBuild passing target line...\n" * 80)
            )
            noisy_test = "Failed Demo.UnitTests.OrderTests.CalculatesTax [12 ms]\n  Error Message:\n   Assert.Equal() Failure\n   Expected: 10\n   Actual: 9\n"
            diag = extract_compact_diagnostics(build_output=noisy_build, test_output=noisy_test, max_chars=1600)
            self.assertEqual(diag["compiler_error_count"], 1)
            self.assertEqual(diag["failed_test_count"], 1)
            self.assertLessEqual(diag["diagnostic_chars"], 1600)
            self.assertIn("CS0103", diag["summary"])

            # Metrics summary reads triad-runs.jsonl & ast-hook-denials.jsonl cleanly
            mdir = repo / ".agents" / ".metrics"
            mdir.mkdir(parents=True)
            (mdir / "triad-runs.jsonl").write_text(
                json.dumps({"all_green": True, "diagnostic_chars": 0}) + "\n"
                + json.dumps({"all_green": False, "diagnostic_chars": 400}) + "\n",
                encoding="utf-8",
            )
            (mdir / "ast-hook-denials.jsonl").write_text(
                json.dumps({"rules": ["SA1402 Violation"]}) + "\n",
                encoding="utf-8",
            )
            msum = metrics_mod.summarize_metrics(repo)
            self.assertEqual(msum["total_evaluator_runs"], 2)
            self.assertEqual(msum["green_rate_pct"], 50.0)
            self.assertEqual(msum["top_ast_denial_rules"][0][0], "SA1402 Violation")

    def test_pluggable_cloud_higher_env_deployment_provider(self) -> None:
        from setup_deployment_env import apply_configuration, discover_project_topology  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dep_dir = root / "deployments" / "deploy"
            dep_dir.mkdir(parents=True)
            for fname in ("deploy.sh", "deploy.ps1"):
                (dep_dir / fname).write_text(
                    (KIT_ROOT / "deployments" / "deploy" / fname).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            disc = discover_project_topology(root)
            is_win = sys.platform == "win32"
            deploy_cmd = (
                'Set-Content -Path cloud-deploy.marker -Value ("DEPLOYED:" + $env:DEPLOY_TARGET + ":" + $env:DEPLOY_PROVIDER)'
                if is_win
                else "echo DEPLOYED:$DEPLOY_TARGET:$DEPLOY_PROVIDER > cloud-deploy.marker"
            )
            apply_configuration(
                repo_root=root,
                discovery=disc,
                project_name="CloudApi",
                deploy_target="staging",
                deploy_provider="gcp-cloud-run",
                deploy_command=deploy_cmd,
                env_name="staging",
            )
            env = {**os.environ, "PYTHON_BIN": sys.executable}
            staging_cmd = (
                ["pwsh", "-NoProfile", "-File", str(dep_dir / "deploy.ps1"), "-Target", "staging"]
                if is_win
                else ["bash", str(dep_dir / "deploy.sh"), "staging"]
            )
            proc = subprocess.run(
                staging_cmd,
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
            self.assertEqual((root / "cloud-deploy.marker").read_text(encoding="utf-8").strip(), "DEPLOYED:staging:gcp-cloud-run")

            # Missing deploy_command on cloud provider must fail with actionable hint
            apply_configuration(
                repo_root=root,
                discovery=disc,
                project_name="CloudApi",
                deploy_target="prod",
                deploy_provider="azure-container-apps",
                deploy_command="",
                env_name="prod",
            )
            prod_cmd = (
                ["pwsh", "-NoProfile", "-File", str(dep_dir / "deploy.ps1"), "-Target", "prod"]
                if is_win
                else ["bash", str(dep_dir / "deploy.sh"), "prod"]
            )
            proc_fail = subprocess.run(
                prod_cmd,
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertNotEqual(proc_fail.returncode, 0)
            self.assertIn("CLOUD_AND_HIGHER_ENV_DEPLOYMENT.md", (proc_fail.stderr or "") + (proc_fail.stdout or ""))


if __name__ == "__main__":
    unittest.main()
