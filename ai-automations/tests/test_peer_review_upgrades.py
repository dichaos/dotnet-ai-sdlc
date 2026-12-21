#!/usr/bin/env python3
"""Unit tests for peer-review architectural upgrades:
1. Hardened triad_evaluator (harness integrity, Enricher allowed_files/do_not_touch scope, cycle budget cap).
2. Clean-Room Validator (`run_clean_room_validation.py`) isolation & protected-harness rejection.
3. Shared Ticket Context Bundle (`materialize_ticket_context_bundle`).
4. 3-Arm Ablation Benchmark Harness (`ai-automations/benchmarks/run_benchmark.py` + `catalog.json`).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
for p in (
    KIT_ROOT / "ai-automations" / "mcp",
    KIT_ROOT / "ai-automations" / "orchestration",
    KIT_ROOT / "ai-automations" / "scripts",
    KIT_ROOT / "ai-automations" / "benchmarks",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import hybrid_rag_mcp as rag_mod  # noqa: E402
import run_benchmark as bench_mod  # noqa: E402
import run_clean_room_validation as clean_room_mod  # noqa: E402
from triad_evaluator import run_evaluation, track_cycle_budget  # noqa: E402


class TestPeerReviewUpgrades(unittest.TestCase):
    def test_triad_evaluator_harness_integrity_scope_and_cycle_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)

            # 1. Protected harness tamper detection blocks Directory.Build.props edits
            rep_tamper = run_evaluation(
                repo,
                explicit_files=[],
                check_harness_integrity=True,
                changed_paths_override=["src/App/Order.cs", "Directory.Build.props"],
            )
            self.assertFalse(rep_tamper["harness_integrity_passed"])
            self.assertFalse(rep_tamper["all_green"])
            self.assertTrue(any("Harness Integrity Violation" in v for v in rep_tamper["violations"]))

            # Explicitly authorized infra ticket (--allow-harness-edits) passes
            rep_allowed = run_evaluation(
                repo,
                explicit_files=[],
                check_harness_integrity=True,
                allow_harness_edits=True,
                changed_paths_override=["Directory.Build.props"],
            )
            self.assertTrue(rep_allowed["harness_integrity_passed"])
            self.assertTrue(rep_allowed["all_green"])

            # 2. Scope enforcement (allowed_files & do_not_touch)
            rep_oos = run_evaluation(
                repo,
                explicit_files=[],
                allowed_files=["src/Domain/*"],
                do_not_touch=["src/Auth/*"],
                changed_paths_override=["src/Auth/TokenService.cs"],
            )
            self.assertFalse(rep_oos["scope_passed"])
            self.assertTrue(any("do_not_touch" in v for v in rep_oos["violations"]))

            rep_outside = run_evaluation(
                repo,
                explicit_files=[],
                allowed_files=["src/Domain/*"],
                changed_paths_override=["src/Api/OtherController.cs"],
            )
            self.assertFalse(rep_outside["scope_passed"])
            self.assertTrue(any("allowed_files" in v for v in rep_outside["violations"]))

            rep_in_scope = run_evaluation(
                repo,
                explicit_files=[],
                allowed_files=["src/Domain/*"],
                changed_paths_override=["src/Domain/Order.cs"],
            )
            self.assertTrue(rep_in_scope["scope_passed"])
            self.assertTrue(rep_in_scope["all_green"])

            # 3. Persistent cycle budget enforcement
            c1 = run_evaluation(repo, explicit_files=[], ticket_id="feat-42", max_cycles=2)
            c2 = run_evaluation(repo, explicit_files=[], ticket_id="feat-42", max_cycles=2)
            c3 = run_evaluation(repo, explicit_files=[], ticket_id="feat-42", max_cycles=2)
            self.assertTrue(c1["all_green"])
            self.assertEqual(c1["cycle_budget"]["cycle"], 1)
            self.assertTrue(c2["all_green"])
            self.assertEqual(c2["cycle_budget"]["cycle"], 2)
            self.assertFalse(c3["all_green"])
            self.assertTrue(c3["cycle_budget"]["exceeded"])
            self.assertTrue(any("Cycle Budget Exceeded" in v for v in c3["violations"]))

            reset = track_cycle_budget(repo, ticket_id="feat-42", max_cycles=2, reset=True)
            self.assertTrue(reset["reset"])
            c_after = run_evaluation(repo, explicit_files=[], ticket_id="feat-42", max_cycles=2)
            self.assertTrue(c_after["all_green"])
            self.assertEqual(c_after["cycle_budget"]["cycle"], 1)

    def test_clean_room_validator_isolates_patch_and_blocks_harness_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / ".gitignore").write_text("bin/\nobj/\n", encoding="utf-8")
            (repo / "Directory.Build.props").write_text("<Project />\n", encoding="utf-8")
            (repo / "src").mkdir()
            (repo / "src" / "Hello.txt").write_text("v1\n", encoding="utf-8")

            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@localhost"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

            # Candidate modifies src/Hello.txt AND leaves dirty ignored artifact bin/stale.tmp
            (repo / "src" / "Hello.txt").write_text("v2\n", encoding="utf-8")
            (repo / "bin").mkdir()
            (repo / "bin" / "stale.tmp").write_text("dirty", encoding="utf-8")

            py_exe = Path(sys.executable).as_posix()
            check_code = (
                "from pathlib import Path; "
                "assert Path('src/Hello.txt').read_text(encoding='utf-8').strip() == 'v2'; "
                "assert not Path('bin/stale.tmp').exists()"
            )
            res_ok = clean_room_mod.run_clean_room_validation(
                repo_root=repo,
                base_ref="HEAD",
                validate_cmd=f'{py_exe} -c "{check_code}"',
            )
            self.assertTrue(res_ok["passed"], res_ok)
            self.assertEqual(res_ok["blocked_harness_files"], [])

            # Candidate tampers with Directory.Build.props -> Clean-Room Validator must reject!
            (repo / "Directory.Build.props").write_text("<Project><!-- weakened --></Project>\n", encoding="utf-8")
            res_blocked = clean_room_mod.run_clean_room_validation(
                repo_root=repo,
                base_ref="HEAD",
                validate_cmd=f'{py_exe} -c "pass"',
            )
            self.assertFalse(res_blocked["passed"])
            self.assertIn("Directory.Build.props", res_blocked["blocked_harness_files"])
            self.assertEqual(res_blocked["exit_code"], 2)

    def test_shared_ticket_context_bundle_materialization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "docs").mkdir(parents=True)
            (repo / "docs" / "PRD.md").write_text(
                "## Pricing Rules\nAll invoice totals must use decimal rounding.\n",
                encoding="utf-8",
            )
            engine = rag_mod.HybridRagEngine(repo)
            old_engine = rag_mod.ENGINE
            try:
                rag_mod.ENGINE = engine
                res = json.loads(
                    rag_mod.materialize_ticket_context_bundle(
                        ticket_id="FEAT-101 Pricing",
                        ticket_summary="Pricing invoice decimal rounding",
                        pattern_types=["ef-entity"],
                        max_chars=4000,
                    )
                )
            finally:
                rag_mod.ENGINE = old_engine

            self.assertEqual(res["status"], "materialized")
            self.assertEqual(len(res["sha256"]), 64)
            json_file = repo / res["json_path"]
            md_file = repo / res["markdown_path"]
            self.assertTrue(json_file.is_file())
            self.assertTrue(md_file.is_file())
            self.assertIn("Shared Ticket Context Bundle", md_file.read_text(encoding="utf-8"))
            self.assertGreaterEqual(res["counts"]["prd_hits"], 1)
            self.assertEqual(res["counts"]["exemplars"], 1)

    def test_three_arm_benchmark_prepare_record_and_summarize(self) -> None:
        catalog = bench_mod.load_catalog()
        self.assertEqual(len(catalog["arms"]), 3)
        self.assertGreaterEqual(len(catalog["tickets"]), 5)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_repo = base / "sample-dotnet"
            (src_repo / ".agents" / "skills" / "ai-sdlc").mkdir(parents=True)
            (src_repo / "ai-automations" / "mcp").mkdir(parents=True)
            (src_repo / "src" / "Demo").mkdir(parents=True)
            (src_repo / "GEMINI.md").write_text("# Contract\n", encoding="utf-8")
            (src_repo / "AGENTS.md").write_text("# Pointer\n", encoding="utf-8")
            (src_repo / "Directory.Build.props").write_text("<Project />\n", encoding="utf-8")
            (src_repo / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8")
            (src_repo / ".agents" / "skills" / "ai-sdlc" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
            (src_repo / "ai-automations" / "mcp" / "hybrid_rag_mcp.py").write_text("# mcp\n", encoding="utf-8")
            (src_repo / "src" / "Demo" / "Order.cs").write_text("namespace Demo;\npublic class Order {}\n", encoding="utf-8")

            arms = bench_mod.prepare_arm_workspaces(src_repo, base / "bench", "T01-domain-currency-pricing")
            arm_a = Path(arms["arm_a_vanilla"])
            arm_b = Path(arms["arm_b_instructions_only"])
            arm_c = Path(arms["arm_c_full_framework"])

            self.assertFalse((arm_a / "GEMINI.md").exists())
            self.assertFalse((arm_a / ".agents").exists())
            self.assertFalse((arm_a / "ai-automations").exists())

            self.assertTrue((arm_b / "GEMINI.md").is_file())
            self.assertTrue((arm_b / ".agents" / "skills" / "ai-sdlc" / "SKILL.md").is_file())
            self.assertFalse((arm_b / ".agents" / "hooks.json").exists())
            self.assertFalse((arm_b / "ai-automations").exists())

            self.assertTrue((arm_c / "GEMINI.md").is_file())
            self.assertTrue((arm_c / ".agents" / "hooks.json").is_file())
            self.assertTrue((arm_c / "ai-automations" / "mcp" / "hybrid_rag_mcp.py").is_file())

            # Simulate an SA1402 violation in Arm A vs clean single-type file in Arm C
            (arm_a / "src" / "Demo" / "Order.cs").write_text(
                "namespace Demo;\npublic class Order {}\npublic class ExtraViolator {}\n",
                encoding="utf-8",
            )
            (arm_c / "src" / "Demo" / "Order.cs").write_text(
                "namespace Demo;\npublic sealed class Order { public decimal Total { get; private set; } }\n",
                encoding="utf-8",
            )

            py_exe = Path(sys.executable).as_posix()
            r_a = bench_mod.evaluate_arm_run(
                ticket_id="T01-domain-currency-pricing",
                arm="arm_a_vanilla",
                workspace_dir=arm_a,
                holdout_cmd=f'{py_exe} -c "import sys; sys.exit(1)"',
                elapsed_seconds=45.0,
                input_tokens=12000,
                output_tokens=2000,
                estimated_usd=0.05,
                review_comments=4,
            )
            r_c = bench_mod.evaluate_arm_run(
                ticket_id="T01-domain-currency-pricing",
                arm="arm_c_full_framework",
                workspace_dir=arm_c,
                holdout_cmd=f'{py_exe} -c "import sys; sys.exit(0)"',
                elapsed_seconds=110.0,
                input_tokens=32000,
                output_tokens=4500,
                estimated_usd=0.14,
                review_comments=0,
            )
            self.assertFalse(r_a["holdout_passed"])
            self.assertGreaterEqual(r_a["ast_violation_count"], 1)
            self.assertTrue(r_c["holdout_passed"])
            self.assertEqual(r_c["ast_violation_count"], 0)

            summary = bench_mod.summarize_benchmark_runs([r_a, r_c])
            self.assertEqual(summary["arms"]["arm_a_vanilla"]["holdout_pass_rate_pct"], 0.0)
            self.assertEqual(summary["arms"]["arm_c_full_framework"]["holdout_pass_rate_pct"], 100.0)
            self.assertEqual(summary["arms"]["arm_c_full_framework"]["guardrail_clean_rate_pct"], 100.0)

            md = bench_mod.render_markdown_summary(summary)
            self.assertIn("3-Arm Ablation Benchmark Summary", md)
            self.assertIn("Arm C (Full `dotnet-ai-sdlc`)", md)


if __name__ == "__main__":
    unittest.main()
