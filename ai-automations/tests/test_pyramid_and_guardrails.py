#!/usr/bin/env python3
"""Tests for the 4-Tier Test Pyramid Gate, Coverage, License, SCA, Deps, and HTML Report Collator."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
SRC_ORCH = KIT_ROOT / "ai-automations" / "orchestration"
SRC_DEP = KIT_ROOT / "deployments"
if str(SRC_ORCH) not in sys.path:
    sys.path.insert(0, str(SRC_ORCH))

from check_and_update_dependencies import run_dependency_audit  # noqa: E402
from triad_evaluator import lock_pyramid_plan, run_evaluation  # noqa: E402


def _load_mod(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check_cov_mod = _load_mod("check_coverage", SRC_DEP / "static-analysis" / "check-coverage.py")
lic_mod = _load_mod("run_license_check", SRC_DEP / "security-checks" / "run-license-check.py")
sca_mod = _load_mod("run_sca_scan", SRC_DEP / "security-checks" / "run-sca-scan.py")
oss_mod = _load_mod("run_oss_security_tools", SRC_DEP / "security-checks" / "run-oss-security-tools.py")
stryker_mod = _load_mod("run_stryker", SRC_DEP / "static-analysis" / "run-stryker.py")
report_mod = _load_mod("collate_report", SRC_DEP / "reports" / "collate-report.py")


class TestPyramidGateAndDeployChecks(unittest.TestCase):
    def test_gate1_pyramid_plan_blocks_missing_integration_and_passes_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unit_file = root / "tests" / "OrderCalculatorTests.cs"
            int_file = root / "tests" / "OrdersIntegrationTests.cs"
            arch_file = root / "tests" / "ArchitectureTests.cs"
            bdd_file = root / "tests" / "Orders.feature"
            unit_file.parent.mkdir(parents=True)

            unit_file.write_text("[Fact]\npublic void A(){}\n[Fact]\npublic void B(){}\n", encoding="utf-8")
            arch_file.write_text("[Fact]\npublic void Domain_Has_No_EfCore(){}\n", encoding="utf-8")
            bdd_file.write_text("Feature: Orders\n  Scenario: Create order\n    Given x\n", encoding="utf-8")

            plan = {
                "unit": {"required": True, "min_tests": 2, "target_files": ["tests/OrderCalculatorTests.cs"], "na_reason": ""},
                "integration": {"required": True, "min_tests": 1, "target_files": ["tests/OrdersIntegrationTests.cs"], "na_reason": ""},
                "architecture": {"required": True, "min_tests": 1, "target_files": ["tests/ArchitectureTests.cs"], "na_reason": ""},
                "bdd": {"required": True, "min_tests": 1, "target_files": ["tests/Orders.feature"], "na_reason": ""},
            }
            plan_path = root / "plan.json"
            lock_path = root / ".agents" / "triad-gate1-plan.lock.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            lock_pyramid_plan(plan_path, lock_path)

            # Without integration file -> must fail deterministically
            rep_missing = run_evaluation(root, plan_lock_path=lock_path, explicit_files=[])
            self.assertFalse(rep_missing["pyramid_passed"])
            self.assertFalse(rep_missing["all_green"])

            # Now create integration file with WebApplicationFactory marker
            int_file.write_text(
                "public class OrdersIntegrationTests { [Fact] public void Api_Returns_200_With_WebApplicationFactory() {} }\n",
                encoding="utf-8",
            )
            rep_ok = run_evaluation(root, plan_lock_path=lock_path, explicit_files=[])
            self.assertTrue(rep_ok["pyramid_passed"], rep_ok)
            self.assertTrue(rep_ok["all_green"])

    def test_cobertura_coverage_enforces_90_percent_and_excludes_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_path = root / "coverage.cobertura.xml"
            out_path = root / "coverage-summary.json"
            xml_path.write_text(
                """<coverage>
  <packages>
    <package name="Demo.Domain">
      <classes>
        <class name="Calc" filename="Calc.cs">
          <lines>
            <line number="1" hits="1"/><line number="2" hits="1"/><line number="3" hits="1"/>
            <line number="4" hits="1"/><line number="5" hits="1"/><line number="6" hits="1"/>
            <line number="7" hits="1"/><line number="8" hits="1"/><line number="9" hits="1"/>
            <line number="10" hits="0"/>
          </lines>
        </class>
      </classes>
    </package>
    <package name="Demo.UnitTests">
      <classes><class name="T" filename="T.cs"><lines><line number="1" hits="0"/></lines></class></classes>
    </package>
  </packages>
</coverage>""",
                encoding="utf-8",
            )
            res = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=90.0)
            self.assertTrue(res["passed"])
            self.assertEqual(res["overall_line_coverage_pct"], 90.0)
            self.assertEqual(len(res["assemblies"]), 1)

            res_strict = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=95.0)
            self.assertFalse(res_strict["passed"])
            self.assertEqual(res_strict["failing_assemblies"], ["Demo.Domain"])

    def test_license_classifier_and_sca_json_parsers(self) -> None:
        self.assertEqual(lic_mod.classify_license("MIT"), "PERMISSIVE")
        self.assertEqual(lic_mod.classify_license("Apache-2.0"), "PERMISSIVE")
        self.assertEqual(lic_mod.classify_license("GPL-3.0-only"), "COPYLEFT_FORBIDDEN")
        self.assertEqual(lic_mod.classify_license("LGPL-2.1-only"), "WEAK_COPYLEFT")

        nuget_raw = json.dumps(
            {
                "projects": [
                    {
                        "path": "src/App.Api.csproj",
                        "frameworks": [
                            {
                                "topLevelPackages": [
                                    {
                                        "id": "SomePkg",
                                        "resolvedVersion": "1.0.0",
                                        "vulnerabilities": [{"severity": "High", "advisoryurl": "https://example.test/advisory"}],
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        )
        vulns = sca_mod.parse_dotnet_vulnerable_json(nuget_raw)
        self.assertEqual(len(vulns), 1)
        self.assertEqual(vulns[0]["severity"], "HIGH")

    def test_dependency_audit_offline_repo_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            api_dir = root / "src" / "Api"
            api_dir.mkdir(parents=True)
            (api_dir / "Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>',
                encoding="utf-8",
            )
            (root / "Dockerfile").write_text("FROM mcr.microsoft.com/dotnet/aspnet:8.0\n", encoding="utf-8")
            rep = run_dependency_audit(root, output_dir=root / "reports")
            self.assertIn("8.0", rep["target_frameworks"])
            self.assertEqual(rep["summary"]["docker_image_count"], 1)
            self.assertTrue((root / "reports" / "dependency-report.json").is_file())

    def test_collate_report_classification_and_gate_html(self) -> None:
        self.assertEqual(report_mod.classify_test_pyramid_tier("ArchitectureTests.Domain_Clean"), "architecture")
        self.assertEqual(report_mod.classify_test_pyramid_tier("OrdersFeature.Scenario1", "Demo.BDD.Tests"), "bdd")
        self.assertEqual(report_mod.classify_test_pyramid_tier("OrdersControllerTests.GetAll"), "integration")
        self.assertEqual(report_mod.classify_test_pyramid_tier("CalculatorTests.Adds"), "unit")

        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "deployments" / "reports" / "2026-12-17"
            rep_dir.mkdir(parents=True)
            (rep_dir / "unittest-results.json").write_text(
                json.dumps({"total": 5, "passed": 5, "failed": 0, "errors": 0, "skipped": 0, "duration_seconds": 0.42, "cases": []}),
                encoding="utf-8",
            )
            (rep_dir / "sca-report.json").write_text(json.dumps({"passed": True, "blocking_count": 0}), encoding="utf-8")
            (rep_dir / "license-report.json").write_text(json.dumps({"passed": True, "forbidden_copyleft_count": 0}), encoding="utf-8")

            html_path = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="TestApp"))
            self.assertTrue(html_path.is_file())
            content = html_path.read_text(encoding="utf-8")
            self.assertIn("Release Gate: PASSED", content)
            self.assertIn("TestApp", content)

    def test_oss_security_parsers_and_stryker_mutation(self) -> None:
        gl_clean = oss_mod.parse_gitleaks_json("[]")
        self.assertTrue(gl_clean["passed"])
        gl_leak = oss_mod.parse_gitleaks_json(json.dumps([{"RuleID": "generic-api-key", "File": "appsettings.json", "StartLine": 4}]))
        self.assertFalse(gl_leak["passed"])
        self.assertEqual(gl_leak["finding_count"], 1)

        ds = oss_mod.parse_devskim_sarif(json.dumps({"runs": [{"results": [{"ruleId": "DS126858", "level": "error", "message": {"text": "Weak hash"}}]}]}))
        self.assertFalse(ds["passed"])
        self.assertEqual(ds["blocking_count"], 1)

        osv = oss_mod.parse_osv_json(json.dumps({"results": [{"packages": [{"package": {"name": "Newtonsoft.Json", "version": "12.0.1"}, "vulnerabilities": [{"id": "GHSA-5crp-9r3c-p9vr"}]}]}]}))
        self.assertFalse(osv["passed"])
        self.assertEqual(osv["vulnerability_count"], 1)

        sbom = oss_mod.parse_syft_cyclonedx(json.dumps({"specVersion": "1.5", "components": [{"name": "a"}, {"name": "b"}]}))
        self.assertEqual(sbom["component_count"], 2)

        grype = oss_mod.parse_grype_json(json.dumps({"matches": [{"vulnerability": {"id": "CVE-2026-1", "severity": "Critical"}, "artifact": {"name": "Pkg", "version": "1.0"}}]}))
        self.assertFalse(grype["passed"])
        self.assertEqual(grype["blocking_count"], 1)

        nuc = oss_mod.parse_nuclei_jsonl('{"template-id": "open-redirect", "info": {"name": "Open Redirect", "severity": "medium"}, "matched-at": "http://localhost"}')
        self.assertFalse(nuc["passed"])
        self.assertEqual(nuc["blocking_count"], 1)

        mut_ok = stryker_mod.parse_stryker_json(
            {"files": {"Calc.cs": {"mutants": [{"status": "Killed"}, {"status": "Killed"}, {"status": "Timeout"}, {"status": "Survived"}]}}},
            min_score=75.0,
        )
        self.assertTrue(mut_ok["passed"])
        self.assertEqual(mut_ok["mutation_score_pct"], 75.0)
        mut_fail = stryker_mod.parse_stryker_json({"files": {"Calc.cs": {"mutants": [{"status": "Survived"}]}}}, min_score=80.0)
        self.assertFalse(mut_fail["passed"])

    def test_collate_report_reflects_all_oss_tools_and_blocks_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "deployments" / "reports" / "2026-12-17"
            rep_dir.mkdir(parents=True)
            (rep_dir / "unittest-results.json").write_text(json.dumps({"total": 10, "passed": 10, "failed": 0, "errors": 0, "skipped": 0, "duration_seconds": 0.5, "cases": []}), encoding="utf-8")
            (rep_dir / "coverage-summary.json").write_text(json.dumps({"passed": True, "overall_line_coverage_pct": 94.5, "min_threshold_pct": 90.0, "assemblies": []}), encoding="utf-8")
            (rep_dir / "stryker-report.json").write_text(json.dumps({"skipped": False, "passed": True, "mutation_score_pct": 88.0, "killed": 22, "survived": 3}), encoding="utf-8")
            (rep_dir / "gitleaks-report.json").write_text(json.dumps({"skipped": False, "passed": True, "finding_count": 0}), encoding="utf-8")
            (rep_dir / "devskim-report.json").write_text(json.dumps({"skipped": False, "passed": True, "finding_count": 0, "blocking_count": 0}), encoding="utf-8")
            (rep_dir / "osv-report.json").write_text(json.dumps({"skipped": False, "passed": True, "vulnerability_count": 0}), encoding="utf-8")
            (rep_dir / "sbom-summary.json").write_text(json.dumps({"skipped": False, "passed": True, "component_count": 42, "spec_version": "1.5"}), encoding="utf-8")
            (rep_dir / "grype-report.json").write_text(json.dumps({"skipped": False, "passed": True, "total_matches": 0, "blocking_count": 0}), encoding="utf-8")
            (rep_dir / "nuclei-report.json").write_text(json.dumps({"skipped": False, "passed": True, "finding_count": 0, "blocking_count": 0}), encoding="utf-8")
            (rep_dir / "sca-report.json").write_text(json.dumps({"passed": True, "blocking_count": 0}), encoding="utf-8")
            (rep_dir / "license-report.json").write_text(json.dumps({"passed": True, "forbidden_copyleft_count": 0}), encoding="utf-8")

            html_path = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="OssSuiteApp"))
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("Release Gate: PASSED", html_text)
            for label in ("Stryker.NET", "Gitleaks", "Microsoft DevSkim", "OSV-Scanner", "Anchore Syft", "42 components", "Anchore Grype", "Nuclei", "88.0%", "Grafana Alloy"):
                self.assertIn(label, html_text)

            # Secret leak must fail the release gate deterministically
            (rep_dir / "gitleaks-report.json").write_text(json.dumps({"skipped": False, "passed": False, "finding_count": 2}), encoding="utf-8")
            html_fail = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="OssSuiteApp")).read_text(encoding="utf-8")
            self.assertIn("Release Gate: FAILED", html_fail)
            self.assertIn("Gitleaks detected secret leak", html_fail)

    def test_triad_evaluator_blocks_skipped_tests_inverted_pyramid_and_missing_locks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tdir = root / "tests"
            tdir.mkdir(parents=True)
            # Skipped and commented-out tests must NOT satisfy min_tests
            (tdir / "CalcUnitTests.cs").write_text(
                '// [Fact] public void Commented() {}\n[Fact(Skip = "later")] public void Skipped() {}\n[Fact] public void RealOne() {}\n',
                encoding="utf-8",
            )
            (tdir / "Calc.feature").write_text(
                "Feature: Calc\n  Scenario: One\n    Given a\n  Scenario: Two\n    Given b\n",
                encoding="utf-8",
            )
            plan = {
                "unit": {"required": True, "min_tests": 1, "target_files": ["tests/CalcUnitTests.cs"], "na_reason": ""},
                "integration": {"required": False, "min_tests": 0, "target_files": [], "na_reason": "Pure math"},
                "architecture": {"required": False, "min_tests": 0, "target_files": [], "na_reason": "No new layers"},
                "bdd": {"required": True, "min_tests": 2, "target_files": ["tests/Calc.feature"], "na_reason": ""},
            }
            plan_path = root / "plan.json"
            lock_path = root / ".agents" / "triad-gate1-plan.lock.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            lock_pyramid_plan(plan_path, lock_path)

            # Inverted pyramid (unit=1 < bdd=2) must fail
            rep_inv = run_evaluation(root, plan_lock_path=lock_path, explicit_files=[])
            self.assertFalse(rep_inv["pyramid_passed"])
            self.assertTrue(any("Inverted pyramid" in v for v in rep_inv["violations"]))

            # Missing locks with require_locks=True must fail closed
            rep_req = run_evaluation(root, lock_path=root / "missing.lock.json", explicit_files=[], require_locks=True)
            self.assertFalse(rep_req["gate1_integrity_passed"])
            self.assertFalse(rep_req["all_green"])

    def test_coverage_branch_threshold_and_empty_assemblies_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_path = root / "coverage-summary.json"
            xml_path = root / "coverage.cobertura.xml"
            xml_path.write_text(
                """<coverage><packages><package name="App.Domain"><classes><class name="C" filename="C.cs">
                <lines>
                  <line number="1" hits="1" branch="true" condition-coverage="50% (1/2)"/>
                  <line number="2" hits="1"/>
                </lines></class></classes></package></packages></coverage>""",
                encoding="utf-8",
            )
            res = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=90.0, min_branch_pct=80.0)
            self.assertFalse(res["passed"])
            self.assertEqual(res["overall_branch_coverage_pct"], 50.0)

            # All assemblies excluded must NOT pass vacuously
            res_empty = check_cov_mod.evaluate_coverage(root, out_path, min_line_pct=90.0, exclude_patterns=["*"])
            self.assertFalse(res_empty["passed"])

    def test_collate_report_blocks_zero_tests_and_handles_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "deployments" / "reports" / "2026-12-17"
            rep_dir.mkdir(parents=True)
            # Write UTF-8 BOM JSON (simulating Windows PowerShell Out-File -Encoding utf8)
            (rep_dir / "sca-report.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"passed": True, "blocking_count": 0}).encode("utf-8"))
            html_zero = Path(report_mod.collate_release_report(rep_dir, repo_root=Path(tmp), project_name="ZeroTestApp")).read_text(encoding="utf-8")
            self.assertIn("Release Gate: FAILED", html_zero)
            self.assertIn("No automated tests executed", html_zero)
            self.assertTrue((rep_dir / "release-summary.md").is_file())

    def test_transitive_license_audit_from_sbom_and_package_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"
            out_dir.mkdir(parents=True)
            (out_dir / "sbom.cdx.json").write_text(
                json.dumps(
                    {
                        "bomFormat": "CycloneDX",
                        "specVersion": "1.5",
                        "components": [
                            {"name": "SneakyTransitivePkg", "version": "1.2.3", "purl": "pkg:nuget/SneakyTransitivePkg@1.2.3", "licenses": [{"license": {"id": "GPL-3.0-only"}}]}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            rep = lic_mod.run_license_audit(root, out_dir)
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["forbidden_copyleft_count"], 1)

    def test_pinned_images_and_hardened_observability_deploy_configs(self) -> None:
        from ai_sdlc_common import PINNED_IMAGES

        for name, img in PINNED_IMAGES.items():
            self.assertNotIn(":latest", img, f"Security image '{name}' must not use floating :latest tag: {img}")
            self.assertIn(":", img, f"Security image '{name}' must be pinned to an explicit version tag: {img}")

        loki_txt = (KIT_ROOT / "ai-automations" / "observability" / "loki-config.yaml").read_text(encoding="utf-8")
        self.assertIn("retention_enabled: true", loki_txt)

        obs_compose = (KIT_ROOT / "ai-automations" / "observability" / "docker-compose.observability.yml").read_text(encoding="utf-8")
        self.assertIn("OBSERVABILITY_BIND_HOST:-127.0.0.1", obs_compose)
        self.assertIn("grafana/tempo:", obs_compose)
        self.assertIn("prometheus_data:/prometheus", obs_compose)

        alloy_txt = (KIT_ROOT / "ai-automations" / "observability" / "config.alloy").read_text(encoding="utf-8")
        self.assertIn("otelcol.exporter.otlp.tempo", alloy_txt)

        deploy_sh = (KIT_ROOT / "deployments" / "deploy" / "deploy.sh").read_text(encoding="utf-8")
        self.assertIn('--exclude ".env*"', deploy_sh.replace('--exclude ".env.*"', '--exclude ".env*"'))
        self.assertIn("printf '%q'", deploy_sh)


if __name__ == "__main__":
    unittest.main()
