#!/usr/bin/env python3
"""Core unit and integration tests for IndieBuilder-AI-SDLC (.NET + Grafana/Loki Edition)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
SRC_MCP = KIT_ROOT / "ai-automations" / "mcp"
SRC_ORCH = KIT_ROOT / "ai-automations" / "orchestration"
SRC_HOOKS = KIT_ROOT / "ai-automations" / "hooks"

for p in (KIT_ROOT, SRC_MCP, SRC_ORCH):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from ast_parser import audit_source_guardrails  # noqa: E402
from fetch_telemetry import advance_checkpoint, fetch_snapshot, is_in_cooldown, parse_iso_utc  # noqa: E402
from hybrid_rag_mcp import HybridRagEngine  # noqa: E402
from install import install_kit  # noqa: E402
from triad_evaluator import lock_feature_spec, run_evaluation  # noqa: E402


class TestAstGuardrailsAndHook(unittest.TestCase):
    def test_valid_single_csharp_class_passes(self) -> None:
        code = "namespace Demo.Domain;\n\npublic sealed class OrderPolicy\n{\n    public bool IsValid(decimal amount) => amount > 0m;\n}\n"
        res = audit_source_guardrails("src/Demo.Domain/OrderPolicy.cs", code)
        self.assertTrue(res["passed"], res)
        self.assertEqual(res["violations"], [])

    def test_sa1402_multiple_types_blocked(self) -> None:
        code = "namespace Demo;\npublic class First {}\npublic class Second {}\n"
        res = audit_source_guardrails("src/Demo/First.cs", code)
        self.assertFalse(res["passed"])
        self.assertTrue(any("SA1402" in v for v in res["violations"]))

    def test_controller_concrete_dbcontext_blocked(self) -> None:
        code = (
            "using Demo.Data;\n"
            "namespace Demo.Api.Controllers;\n"
            "public class OrdersController\n"
            "{\n"
            "    private readonly AppDbContext _db;\n"
            "    public OrdersController(AppDbContext db) => _db = db;\n"
            "}\n"
        )
        res = audit_source_guardrails("src/Demo.Api/Controllers/OrdersController.cs", code)
        self.assertFalse(res["passed"])
        self.assertTrue(any("CQRS/SOLID Violation" in v for v in res["violations"]))

    def test_query_handler_mutation_blocked(self) -> None:
        code = (
            "namespace Demo.Queries;\n"
            "public class GetOrdersQueryHandler\n"
            "{\n"
            "    public void Handle() { _writeDb.SaveChangesAsync(); }\n"
            "}\n"
        )
        res = audit_source_guardrails("src/Demo.Queries/GetOrdersQueryHandler.cs", code)
        self.assertFalse(res["passed"])
        self.assertTrue(any("CQRS Read/Write" in v for v in res["violations"]))

    def test_domain_efcore_import_blocked(self) -> None:
        code = "using Microsoft.EntityFrameworkCore;\nnamespace Demo.Domain;\npublic class Invoice {}\n"
        res = audit_source_guardrails("src/Demo.Domain/Invoice.cs", code)
        self.assertFalse(res["passed"])
        self.assertTrue(any("Layer Boundary" in v for v in res["violations"]))

    def test_raw_sql_connection_blocked(self) -> None:
        code = "using Npgsql;\nnamespace Demo;\npublic class Repo { public void Run() { using var c = new NpgsqlConnection(); } }\n"
        res = audit_source_guardrails("src/Demo/Repo.cs", code)
        self.assertFalse(res["passed"])
        self.assertTrue(any("DIP/CQRS Violation" in v for v in res["violations"]))

    def test_banned_import_from_devsecops_config_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules_dir = root / "ai-automations" / "rules"
            rules_dir.mkdir(parents=True)
            (rules_dir / "devsecops.config.json").write_text(
                json.dumps({"banned_csharp_imports": ["TechTalk.SpecFlow", "MediatR"]}),
                encoding="utf-8",
            )
            code = "using MediatR;\nnamespace Demo;\npublic class Handler {}\n"
            res = audit_source_guardrails("src/Demo/Handler.cs", code, repo_root=root)
            self.assertFalse(res["passed"])
            self.assertTrue(any("MediatR" in v for v in res["violations"]))

    def test_pre_write_hook_blocks_sa1402_via_subprocess(self) -> None:
        hook_script = SRC_HOOKS / "pre_write_ast_gate.py"
        payload = {
            "toolCall": {
                "name": "write_file",
                "args": {
                    "Path": "src/Demo/Multi.cs",
                    "Content": "public class A {}\npublic class B {}\n",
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
        decision = json.loads(proc.stdout)["decision"]
        self.assertEqual(decision, "deny")

    def test_pre_write_hook_allows_clean_code(self) -> None:
        hook_script = SRC_HOOKS / "pre_write_ast_gate.py"
        payload = {
            "toolCall": {
                "name": "write_file",
                "args": {
                    "Path": "src/Demo/Single.cs",
                    "Content": "namespace Demo;\npublic class Single {}\n",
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
        decision = json.loads(proc.stdout)["decision"]
        self.assertEqual(decision, "allow")

    def test_pre_write_hook_blocks_edit_file_multi_edits_array(self) -> None:
        hook_script = SRC_HOOKS / "pre_write_ast_gate.py"
        with tempfile.TemporaryDirectory() as tmp:
            cs_file = Path(tmp) / "src" / "Demo" / "Service.cs"
            cs_file.parent.mkdir(parents=True)
            cs_file.write_text("namespace Demo;\npublic class Service {}\n", encoding="utf-8")
            payload = {
                "toolCall": {
                    "name": "edit_file",
                    "args": {
                        "Path": str(cs_file),
                        "Edits": [
                            {
                                "Target": "public class Service {}",
                                "Replacement": "public class Service {}\npublic class SneakyExtraType {}",
                            }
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

    def test_domain_dict_layer_boundaries_and_ireaddbcontext_controller(self) -> None:
        # Dict-style layer_boundaries in kit's devsecops.config.json must block Npgsql & Dapper in Domain
        dapper_code = "using Dapper;\nnamespace Demo.Domain;\npublic class Pricing {}\n"
        res_dapper = audit_source_guardrails("src/Demo.Domain/Pricing.cs", dapper_code, repo_root=KIT_ROOT)
        self.assertFalse(res_dapper["passed"])
        self.assertTrue(any("Dapper" in v for v in res_dapper["violations"]))

        # Interface IReadDbContext in Controller must NOT false-positive
        iface_ctrl = (
            "namespace Demo.Api.Controllers;\n"
            "public class ReportsController\n"
            "{\n"
            "    // Never inject AppDbContext directly\n"
            "    private readonly IReadDbContext _readDb;\n"
            "    public ReportsController(IReadDbContext readDb) => _readDb = readDb;\n"
            "}\n"
        )
        res_ok = audit_source_guardrails("src/Demo.Api/Controllers/ReportsController.cs", iface_ctrl, repo_root=KIT_ROOT)
        self.assertTrue(res_ok["passed"], res_ok)

    def test_missing_tree_sitter_fails_closed(self) -> None:
        import ast_parser as ap

        orig = ap.HAS_TREE_SITTER
        try:
            ap.HAS_TREE_SITTER = False
            res = ap.audit_source_guardrails("src/Demo/Any.cs", "public class A {}\n")
            self.assertFalse(res["passed"])
            self.assertTrue(any("AST Engine Unavailable" in v for v in res["violations"]))
        finally:
            ap.HAS_TREE_SITTER = orig


class TestHybridRagAndTelemetry(unittest.TestCase):
    def test_hybrid_rag_search_record_and_superseded_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "docs" / "adr").mkdir(parents=True)
            (repo / "ai-automations" / "rag" / "decisions").mkdir(parents=True)
            (repo / "docs" / "AI_ARCHITECTURE.md").write_text(
                "# Clean Architecture\nUse Reqnroll and Serilog Grafana Loki logging.\n",
                encoding="utf-8",
            )
            (repo / "ai-automations" / "rag" / "decisions" / "old.md").write_text(
                "# Old Legacy Advice\nStatus: Superseded\nUse SpecFlow everywhere.\n",
                encoding="utf-8",
            )
            engine = HybridRagEngine(repo)
            hits = engine.search_hybrid("Reqnroll Grafana Loki", top_k=5)
            paths = [h["path"] for h in hits]
            self.assertIn("docs/AI_ARCHITECTURE.md", paths)
            self.assertFalse(any("old.md" in p for p in paths))

            saved = engine.record_living_memory("ai-pin", "serilog-loki", "Always tag logs with app and environment", "Needed for Loki LogQL")
            self.assertTrue((repo / saved["file"]).is_file())
            time.sleep(0.02)
            # Re-query without recreating engine -> auto-refreshes index on disk change
            hits2 = engine.search_hybrid("serilog-loki LogQL", top_k=5)
            self.assertTrue(any("serilog-loki" in h["path"] or "serilog-loki" in h["content"].lower() for h in hits2))

    def test_hybrid_rag_self_test_cli(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SRC_MCP / "hybrid_rag_mcp.py"), "--self-test"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Indexed", proc.stdout)
        self.assertIn("SA1402 Violation", proc.stdout)

    def test_gapless_telemetry_crash_safe_checkpoint_and_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "sre-state.json"
            snap_path = root / "sre-snap.json"

            snap = fetch_snapshot(
                state_path=state_path,
                snapshot_path=snap_path,
                prometheus_url="http://127.0.0.1:19999",
                loki_url="http://127.0.0.1:19998",
                grafana_url="http://127.0.0.1:19997",
                pg_container="nonexistent-pg-ctr",
            )
            self.assertFalse(state_path.exists(), "Crash-safe guarantee violated: snapshot must NOT advance state!")
            self.assertIn("windowStartUtc", snap)
            self.assertIn("windowEndUtc", snap)

            updated = advance_checkpoint(
                state_path=state_path,
                window_start_utc=snap["windowStartUtc"],
                window_end_utc=snap["windowEndUtc"],
                cooldown_signatures=["ERR-TIMEOUT-504"],
                cooldown_hours=6,
            )
            self.assertEqual(updated["lastExecutionTimeUtc"], snap["windowEndUtc"])
            self.assertEqual(updated["runsCount"], 1)
            self.assertTrue(is_in_cooldown(updated, "ERR-TIMEOUT-504", parse_iso_utc(snap["windowEndUtc"])))


class TestInstallerAndFeatureLock(unittest.TestCase):
    def test_install_kit_full_dotnet_layout_and_isolated_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "MyDotNetService"
            gemini_dir = base / "gemini_config"
            gemini_dir.mkdir(parents=True)
            (gemini_dir / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"existing-server": {"command": "echo"}}}),
                encoding="utf-8",
            )
            # Create minimal .csproj so discovery succeeds
            api_dir = target / "src" / "MyService.Api"
            api_dir.mkdir(parents=True)
            (api_dir / "MyService.Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>',
                encoding="utf-8",
            )

            res = install_kit(
                target=target,
                install_sre_automation=True,
                gemini_config_dir=gemini_dir,
            )
            self.assertEqual(res["status"], "installed")

            # Verify core artifacts installed cleanly
            for rel in (
                "GEMINI.md",
                "AGENTS.md",
                ".editorconfig",
                ".semgrepignore",
                "Directory.Build.props",
                ".agents/hooks.json",
                ".agents/rules/mandatory-ai-sdlc.md",
                ".agents/agents/QA-spec-agent.md",
                ".agents/agents/sre-anomaly-detector-agent.md",
                ".agents/skills/ai-sdlc/SKILL.md",
                ".agents/skills/setup-deployment-env/SKILL.md",
                "ai-automations/mcp/hybrid_rag_mcp.py",
                "ai-automations/hooks/pre_write_ast_gate.py",
                "ai-automations/orchestration/setup_deployment_env.py",
                "ai-automations/orchestration/triad_evaluator.py",
                "ai-automations/observability/docker-compose.observability.yml",
                "ai-automations/observability/grafana/dashboards/loki-error-logs-dashboard.json",
                "infrastructure/monitoring/loki-config.yaml",
                "deployments/ci-gate.sh",
                "deployments/ci-gate.ps1",
                "deployments/deploy/deploy.config.json",
                "deployments/reports/collate-report.py",
                "deployments/security-checks/run-oss-security-tools.py",
                "deployments/static-analysis/run-stryker.py",
                "ai-automations/scripts/install-oss-tools.sh",
                "ai-automations/templates/dotnet/Logging/OpenTelemetryExtensions.cs",
                "ai-automations/templates/ci/woodpecker.yml",
                ".github/workflows/ai-sdlc-ci-gate.yml",
                "docs/prompts/SETUP_DEPLOYMENT_PROMPT.md",
            ):
                self.assertTrue((target / rel).is_file(), f"Missing installed file: {rel}")

            # Verify existing MCP server preserved alongside project-namespaced codebase-rag-<slug>
            mcp_data = json.loads((gemini_dir / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertIn("existing-server", mcp_data["mcpServers"])
            self.assertIn("codebase-rag-mydotnetservice", mcp_data["mcpServers"])
            self.assertTrue((target / ".agents" / ".ai-sdlc-manifest.json").is_file())

            # Installing a second project must NOT overwrite Project 1's MCP server
            target2 = base / "SecondDotNetApp"
            target2.mkdir(parents=True)
            res2 = install_kit(target=target2, gemini_config_dir=gemini_dir, auto_discover=False)
            self.assertEqual(res2["mcp_server_name"], "codebase-rag-seconddotnetapp")
            mcp_data2 = json.loads((gemini_dir / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertIn("codebase-rag-mydotnetservice", mcp_data2["mcpServers"])
            self.assertIn("codebase-rag-seconddotnetapp", mcp_data2["mcpServers"])

            # --upgrade preserves user-owned deploy.config.json while refreshing framework files
            dep_cfg_path = target / "deployments" / "deploy" / "deploy.config.json"
            dep_cfg_path.write_text(json.dumps({"deploy_target": "remote", "target_host": "10.0.0.99"}), encoding="utf-8")
            up_res = install_kit(target=target, upgrade=True, gemini_config_dir=gemini_dir)
            self.assertEqual(up_res["status"], "upgraded")
            preserved = json.loads(dep_cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(preserved["target_host"], "10.0.0.99")

            # Verify hooks.json has valid root-relative script path (no legacy ../)
            hooks_txt = (target / ".agents" / "hooks.json").read_text(encoding="utf-8")
            self.assertNotIn("../ai-automations/", hooks_txt)
            self.assertIn("ai-automations/hooks/pre_write_ast_gate.py", hooks_txt)

            # Verify 3 project-scoped SRE sidecars installed
            self.assertEqual(len(res["sre_sidecars"]), 3)
            for s in res["sre_sidecars"]:
                self.assertTrue(Path(s).is_file())

    def test_gate1_feature_sha256_lock_blocks_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            feat = root / "Order.feature"
            feat.write_text("Feature: Order\n  Scenario: Submit\n    Given a cart\n", encoding="utf-8")
            lock = root / ".agents" / "triad-gate1.lock.json"
            lock_feature_spec(feat, lock)

            rep_ok = run_evaluation(root, lock_path=lock, explicit_files=[])
            self.assertTrue(rep_ok["all_green"])

            feat.write_text("Feature: Order\n  Scenario: Weakened\n    Given nothing\n", encoding="utf-8")
            rep_tampered = run_evaluation(root, lock_path=lock, explicit_files=[])
            self.assertFalse(rep_tampered["gate1_integrity_passed"])
            self.assertFalse(rep_tampered["all_green"])


if __name__ == "__main__":
    unittest.main()
