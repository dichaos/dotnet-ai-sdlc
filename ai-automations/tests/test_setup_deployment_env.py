#!/usr/bin/env python3
"""Tests for .NET Deployment Discovery (DB, OpenAPI, Frontend, Stage-0 Runner), Dashboards, and Repo Purity."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
SRC_ORCH = KIT_ROOT / "ai-automations" / "orchestration"
SRC_SCRIPTS = KIT_ROOT / "ai-automations" / "scripts"
for p in (SRC_ORCH, SRC_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from run_antigravity_stage0_agent import dispatch_stage0, resolve_stage0_runner  # noqa: E402
from setup_deployment_env import apply_configuration, discover_project_topology  # noqa: E402


class TestSetupDeploymentEnvironment(unittest.TestCase):
    def test_discover_and_configure_local_and_remote_dotnet_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SampleApp.sln").write_text("", encoding="utf-8")
            for rel, content in (
                (
                    "src/SampleApp.Api/SampleApp.Api.csproj",
                    '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net9.0</TargetFramework></PropertyGroup>'
                    '<ItemGroup><PackageReference Include="Microsoft.AspNetCore.OpenApi" Version="9.0.0" />'
                    '<PackageReference Include="Npgsql.EntityFrameworkCore.PostgreSQL" Version="9.0.0" /></ItemGroup></Project>',
                ),
                (
                    "src/SampleApp.Api/Program.cs",
                    'app.MapOpenApi();\napp.MapHealthChecks("/healthz");\n',
                ),
                (
                    "src/SampleApp.Api/Properties/launchSettings.json",
                    '{"profiles": {"http": {"applicationUrl": "http://localhost:5188"}}}',
                ),
                ("tests/SampleApp.UnitTests/SampleApp.UnitTests.csproj", '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="xunit" Version="2.9.0" /></ItemGroup></Project>'),
                ("tests/SampleApp.IntegrationTests/SampleApp.IntegrationTests.csproj", '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="Microsoft.AspNetCore.Mvc.Testing" Version="9.0.0" /></ItemGroup></Project>'),
                ("tests/SampleApp.ArchitectureTests/SampleApp.ArchitectureTests.csproj", '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="NetArchTest.Rules" Version="1.3.2" /></ItemGroup></Project>'),
                ("tests/SampleApp.BDD.Tests/SampleApp.BDD.Tests.csproj", '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="Reqnroll.xUnit" Version="2.2.0" /></ItemGroup></Project>'),
                ("web/package.json", '{"name": "sample-web", "dependencies": {"react": "^19.0.0"}}'),
                ("docker-compose.yml", "services:\n  db:\n    image: postgres:17\n    environment:\n      POSTGRES_USER: sample_user\n      POSTGRES_DB: sample_db\n"),
            ):
                f = root / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(content, encoding="utf-8")

            obs_dir = root / "ai-automations" / "observability"
            obs_dir.mkdir(parents=True)
            (obs_dir / "prometheus.yml").write_text("  - job_name: 'api'\n    static_configs:\n      - targets: ['host.docker.internal:5000']\n", encoding="utf-8")

            disc = discover_project_topology(root)
            self.assertEqual(disc["primary_solution"], "SampleApp.sln")
            self.assertEqual(disc["primary_api_project"], "src/SampleApp.Api/SampleApp.Api.csproj")
            self.assertEqual(disc["primary_bdd_project"], "tests/SampleApp.BDD.Tests/SampleApp.BDD.Tests.csproj")
            self.assertEqual(disc["primary_architecture_project"], "tests/SampleApp.ArchitectureTests/SampleApp.ArchitectureTests.csproj")
            self.assertEqual(disc["primary_frontend_dir"], "web")
            self.assertEqual(disc["detected_api_port"], 5188)
            self.assertEqual(disc["detected_health_path"], "/healthz")
            self.assertEqual(disc["detected_openapi_path"], "/openapi/v1.json")
            self.assertEqual(disc["detected_db_engine"], "postgres")
            self.assertEqual(disc["detected_pg_user"], "sample_user")
            self.assertEqual(disc["detected_pg_db"], "sample_db")

            apply_configuration(
                repo_root=root,
                discovery=disc,
                project_name="SampleApp",
                deploy_target="remote",
                target_host="10.20.30.40",
                ssh_port=2222,
                ssh_user="deployer",
                remote_path="/srv/sampleapp",
                dast_mode="required",
                stage0_mode="local-rag",
            )

            dev_cfg = json.loads((root / "ai-automations" / "rules" / "devsecops.config.json").read_text(encoding="utf-8"))
            dep_cfg = json.loads((root / "deployments" / "deploy" / "deploy.config.json").read_text(encoding="utf-8"))
            prom_txt = (obs_dir / "prometheus.yml").read_text(encoding="utf-8")

            self.assertEqual(dev_cfg["solution_path"], "SampleApp.sln")
            self.assertEqual(dev_cfg["frontend_path"], "web")
            self.assertTrue(dev_cfg["frontend_enabled"])
            self.assertEqual(dev_cfg["openapi_url"], "http://host.docker.internal:5188/openapi/v1.json")
            self.assertEqual(dev_cfg["health_url"], "http://localhost:5188/healthz")
            self.assertEqual(dev_cfg["dast_mode"], "required")
            self.assertEqual(dev_cfg["db_engine"], "postgres")
            self.assertEqual(dev_cfg["stage0_runner"]["mode"], "local-rag")
            self.assertNotIn("db_migration_mode", dep_cfg)
            self.assertNotIn("db_migration_command", dep_cfg)
            self.assertEqual(dep_cfg["target_host"], "10.20.30.40")
            self.assertEqual(dep_cfg["ssh_port"], 2222)
            self.assertIn("host.docker.internal:5188", prom_txt)

    def test_stage0_runner_resolution_and_local_rag_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ai-automations" / "rules").mkdir(parents=True)
            (root / "docs").mkdir(parents=True)
            (root / "docs" / "AI_ARCHITECTURE.md").write_text("# Arch\nGrafana Loki Prometheus\n", encoding="utf-8")
            (root / "ai-automations" / "rules" / "devsecops.config.json").write_text(
                json.dumps({"stage0_runner": {"mode": "local-rag", "command": "", "require_external_cli": False}}),
                encoding="utf-8",
            )
            mode, cmd, req = resolve_stage0_runner(root, "sre")
            self.assertEqual((mode, cmd, req), ("local-rag", "", False))

            prompt = root / "prompt.md"
            report = root / "report.md"
            prompt.write_text("# SRE Check", encoding="utf-8")
            rc = dispatch_stage0(root, "sre", prompt, report)
            self.assertEqual(rc, 0)
            self.assertIn("local-rag", report.read_text(encoding="utf-8"))

    def test_deploy_sh_rejects_unconfigured_remote_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dep_dir = root / "deployments" / "deploy"
            dep_dir.mkdir(parents=True)
            for fname in ("deploy.sh", "deploy.ps1", "deploy.config.json", "generate-production-config.py"):
                (dep_dir / fname).write_text((KIT_ROOT / "deployments" / "deploy" / fname).read_text(encoding="utf-8"), encoding="utf-8")
            env = {**os.environ, "PYTHON_BIN": sys.executable}
            if sys.platform == "win32":
                cmd = ["pwsh", "-NoProfile", "-File", str(dep_dir / "deploy.ps1"), "-Target", "remote"]
            else:
                cmd = ["bash", str(dep_dir / "deploy.sh"), "remote"]
            proc = subprocess.run(
                cmd,
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("setup-deployment-env", (proc.stderr or "") + (proc.stdout or ""))

    def test_observability_dashboards_valid_json_and_zero_leaks_or_migrations(self) -> None:
        dash_dir = KIT_ROOT / "ai-automations" / "observability" / "grafana" / "dashboards"
        dashboards = sorted(dash_dir.glob("*.json"))
        self.assertGreaterEqual(len(dashboards), 4)
        for d in dashboards:
            parsed = json.loads(d.read_text(encoding="utf-8"))
            self.assertTrue(parsed.get("title"), f"Dashboard missing title: {d.name}")

        # Verify src/ stays clean for user .NET source code (only .gitkeep)
        src_entries = [p.name for p in (KIT_ROOT / "src").iterdir()]
        self.assertEqual(src_entries, [".gitkeep"], f"src/ should remain reserved for user .NET code: {src_entries}")

        forbidden_markers = ("eTrack2", "ePressure", "lafarge-gr", "192.168.8.34", "etrack2-rag", "ActCrm", "db_migration_command", "DB_MIGRATION_CMD")
        scan_roots = (KIT_ROOT / ".agents", KIT_ROOT / "ai-automations", KIT_ROOT / "deployments", KIT_ROOT / "docs")
        for scan_root in scan_roots:
            for path in sorted(scan_root.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or "tests" in path.parts:
                    continue
                if path.suffix in (".py", ".sh", ".ps1", ".json", ".yml", ".yaml", ".md", ".cs", ".config", ".runsettings", ".template"):
                    text = path.read_text(encoding="utf-8", errors="ignore")
                    for marker in forbidden_markers:
                        self.assertNotIn(
                            marker.lower(),
                            text.lower(),
                            f"Found forbidden marker '{marker}' in generic kit file: {path}",
                        )


if __name__ == "__main__":
    unittest.main()
