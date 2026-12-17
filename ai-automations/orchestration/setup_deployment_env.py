#!/usr/bin/env python3
"""Project Topology Discovery & Deployment Environment Configurator.

Inspects any .NET repository (plus optional React/TypeScript SPA, Dockerfiles,
Docker Compose files, Properties/launchSettings.json, Program.cs, running DB containers,
and installed AI CLIs) and configures everything cleanly in:
  - ai-automations/rules/devsecops.config.json
  - deployments/deploy/deploy.config.json
  - ai-automations/observability/prometheus.yml

Auto-discovers and wires:
  - Solution / API / Unit / Integration / Architecture / BDD projects & frontend SPA
  - Database observability target (`db_engine`, `pg_container`, `pg_user`, `pg_db`)
  - API port, `/health` route, and OpenAPI DAST URL (.NET 8 Swashbuckle vs .NET 9+ MapOpenApi)
  - Stage-0 headless AI runner (`agy`, `claude`, `codex`, `gemini`, custom command, or `local-rag`)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from pathlib import Path
from typing import Any, Dict, List, Optional


SKIP_DIR_NAMES = {
    ".git",
    "node_modules",
    "bin",
    "obj",
    ".venv",
    "venv",
    "__pycache__",
    "reports",
    "TestResults",
    "dist",
    "build",
    "ai-automations",
}


def _iter_repo_files(repo_root: Path, suffixes: tuple[str, ...]) -> List[Path]:
    matches: List[Path] = []
    for path in sorted(repo_root.rglob("*")):
        if any(part in SKIP_DIR_NAMES for part in path.parts):
            continue
        if path.is_file() and path.suffix.lower() in suffixes:
            matches.append(path)
    return matches


def _classify_csproj(csproj_path: Path) -> Dict[str, Any]:
    rel = csproj_path.as_posix()
    text = csproj_path.read_text(encoding="utf-8", errors="ignore")
    sdk = ""
    target_framework = ""
    try:
        root = ET.fromstring(text)
        sdk = root.attrib.get("Sdk", "")
        tf_node = root.find(".//TargetFramework")
        if tf_node is None:
            tf_node = root.find(".//TargetFrameworks")
        if tf_node is not None and tf_node.text:
            target_framework = tf_node.text.strip()
    except ET.ParseError:
        pass

    lower_name = csproj_path.stem.lower()
    lower_text = text.lower()
    is_test = (
        "istestproject>true" in lower_text
        or "xunit" in lower_text
        or "nunit" in lower_text
        or "mstest" in lower_text
        or lower_name.endswith((".tests", ".test", "tests"))
    )

    tier = "library"
    if "reqnroll" in lower_text or "bdd" in lower_name:
        tier = "bdd"
    elif "netarchtest" in lower_text or "architecture" in lower_name:
        tier = "architecture"
    elif is_test and ("integration" in lower_name or "webapplicationfactory" in lower_text or "testcontainers" in lower_text):
        tier = "integration"
    elif is_test:
        tier = "unit"
    elif "microsoft.net.sdk.web" in sdk.lower() or lower_name.endswith((".api", "api", ".web", ".server")):
        tier = "api"
    elif "microsoft.net.sdk.worker" in sdk.lower() or "worker" in lower_name:
        tier = "worker"

    return {
        "name": csproj_path.stem,
        "path": rel,
        "sdk": sdk,
        "target_framework": target_framework,
        "tier": tier,
    }


def _detect_docker_containers() -> List[Dict[str, str]]:
    try:
        res = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}|{{.Image}}|{{.Ports}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode != 0:
            return []
        containers: List[Dict[str, str]] = []
        for line in res.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                containers.append({"name": parts[0].strip(), "image": parts[1].strip(), "ports": parts[2].strip()})
        return containers
    except (OSError, subprocess.SubprocessError):
        return []


def _detect_api_metadata(repo_root: Path, primary_api_rel: str, dockerfiles: List[str]) -> Dict[str, Any]:
    """Detects HTTP port, health path, and Swashbuckle vs native MapOpenApi spec route."""
    api_port = 5000
    health_path = "/health"
    openapi_path = "/swagger/v1/swagger.json"

    if primary_api_rel:
        api_dir = repo_root / Path(primary_api_rel).parent
        csproj_text = (repo_root / primary_api_rel).read_text(encoding="utf-8", errors="ignore")
        program_cs = api_dir / "Program.cs"
        prog_text = program_cs.read_text(encoding="utf-8", errors="ignore") if program_cs.is_file() else ""

        # Detect native ASP.NET Core OpenAPI (.NET 9+) vs Swashbuckle
        has_native_openapi = "Microsoft.AspNetCore.OpenApi" in csproj_text or "MapOpenApi" in prog_text
        has_swashbuckle = "Swashbuckle" in csproj_text or "UseSwagger" in prog_text
        if has_native_openapi and not has_swashbuckle:
            openapi_path = "/openapi/v1.json"

        # Detect MapHealthChecks("/...") route
        m_health = re.search(r'MapHealthChecks\s*\(\s*"([^"]+)"', prog_text)
        if m_health:
            health_path = m_health.group(1)

        # Detect port from launchSettings.json
        launch_settings = api_dir / "Properties" / "launchSettings.json"
        if launch_settings.is_file():
            try:
                ls = json.loads(launch_settings.read_text(encoding="utf-8"))
                for profile in (ls.get("profiles") or {}).values():
                    urls = str(profile.get("applicationUrl", ""))
                    m_port = re.search(r"http://(?:localhost|0\.0\.0\.0|\*|127\.0\.0\.1):(\d+)", urls)
                    if m_port:
                        api_port = int(m_port.group(1))
                        break
            except (OSError, json.JSONDecodeError, ValueError):
                pass

    # Fallback: Dockerfile EXPOSE if port still default 5000
    if api_port == 5000 and dockerfiles:
        for df in dockerfiles:
            txt = (repo_root / df).read_text(encoding="utf-8", errors="ignore")
            m_exp = re.search(r"^\s*EXPOSE\s+(\d+)", txt, flags=re.MULTILINE | re.IGNORECASE)
            if m_exp:
                api_port = int(m_exp.group(1))
                break

    return {
        "detected_api_port": api_port,
        "detected_health_path": health_path,
        "detected_openapi_path": openapi_path,
    }


def _detect_database_observability(
    repo_root: Path,
    compose_files: List[str],
    containers: List[Dict[str, str]],
) -> Dict[str, Any]:
    """Detects database engine and Docker PostgreSQL telemetry target (pg_stat_statements)."""
    db_engine = "none"
    pg_container = "postgres"
    pg_user = "postgres"
    pg_db = "appdb"

    # Scan .csproj packages for EF Core / DB drivers
    for csproj in sorted(repo_root.rglob("*.csproj")):
        if any(p in SKIP_DIR_NAMES for p in csproj.parts):
            continue
        lower = csproj.read_text(encoding="utf-8", errors="ignore").lower()
        if "npgsql" in lower:
            db_engine = "postgres"
            break
        if "sqlserver" in lower:
            db_engine = "sqlserver"
        elif "sqlite" in lower and db_engine == "none":
            db_engine = "sqlite"

    # Scan compose YAML for POSTGRES_USER / POSTGRES_DB / container_name
    for rel_cf in compose_files:
        txt = (repo_root / rel_cf).read_text(encoding="utf-8", errors="ignore")
        if re.search(r"(postgres|timescaledb)", txt, re.IGNORECASE):
            db_engine = "postgres"
            m_usr = re.search(r"POSTGRES_USER\s*[:=]\s*([^\s#'\"]+)", txt)
            m_db = re.search(r"POSTGRES_DB\s*[:=]\s*([^\s#'\"]+)", txt)
            if m_usr:
                pg_user = m_usr.group(1)
            if m_db:
                pg_db = m_db.group(1)

    for c in containers:
        if "postgres" in c["image"].lower() or "timescale" in c["image"].lower() or "postgres" in c["name"].lower():
            db_engine = "postgres"
            pg_container = c["name"]
            break

    return {
        "detected_db_engine": db_engine,
        "detected_pg_container": pg_container if db_engine == "postgres" else "",
        "detected_pg_user": pg_user,
        "detected_pg_db": pg_db,
    }


def _detect_stage0_ai_clis() -> List[str]:
    found: List[str] = []
    for cli in ("agy", "claude", "codex", "gemini"):
        if shutil.which(cli):
            found.append(cli)
    return found


def discover_project_topology(repo_root: Path) -> Dict[str, Any]:
    """Deterministically discovers .NET solution, test tiers, SPAs, DB, OpenAPI, and AI CLIs."""
    repo_root = repo_root.resolve()
    solutions = [
        p.relative_to(repo_root).as_posix()
        for p in _iter_repo_files(repo_root, (".sln", ".slnx"))
    ]
    csprojs = [_classify_csproj(p) for p in _iter_repo_files(repo_root, (".csproj",))]
    for item in csprojs:
        item["path"] = Path(item["path"]).resolve().relative_to(repo_root).as_posix()

    package_jsons = [
        p.relative_to(repo_root).parent.as_posix()
        for p in _iter_repo_files(repo_root, (".json",))
        if p.name == "package.json"
    ]
    dockerfiles = [
        p.relative_to(repo_root).as_posix()
        for p in sorted(repo_root.rglob("Dockerfile*"))
        if not any(part in SKIP_DIR_NAMES for part in p.parts) and p.is_file()
    ]
    compose_files = sorted(
        set(
            p.relative_to(repo_root).as_posix()
            for pat in ("docker-compose*.yml", "docker-compose*.yaml", "compose*.yml", "compose*.yaml")
            for p in repo_root.rglob(pat)
            if not any(part in SKIP_DIR_NAMES for part in p.parts) and p.is_file()
        )
    )

    api_projects = [c for c in csprojs if c["tier"] == "api"]
    bdd_projects = [c for c in csprojs if c["tier"] == "bdd"]
    arch_projects = [c for c in csprojs if c["tier"] == "architecture"]
    unit_projects = [c for c in csprojs if c["tier"] == "unit"]
    integration_projects = [c for c in csprojs if c["tier"] == "integration"]

    primary_api = api_projects[0]["path"] if api_projects else ""
    api_meta = _detect_api_metadata(repo_root, primary_api, dockerfiles)
    containers = _detect_docker_containers()
    db_meta = _detect_database_observability(repo_root, compose_files, containers)
    ai_clis = _detect_stage0_ai_clis()

    project_name = Path(solutions[0]).stem if solutions else repo_root.name
    primary_web = (
        [d for d in package_jsons if d != "."][0]
        if [d for d in package_jsons if d != "."]
        else (package_jsons[0] if package_jsons else "")
    )

    return {
        "repo_root": repo_root.as_posix(),
        "project_name": project_name,
        "solutions": solutions,
        "primary_solution": solutions[0] if solutions else "",
        "api_projects": api_projects,
        "primary_api_project": primary_api,
        "unit_test_projects": unit_projects,
        "integration_test_projects": integration_projects,
        "architecture_test_projects": arch_projects,
        "primary_architecture_project": arch_projects[0]["path"] if arch_projects else "",
        "bdd_test_projects": bdd_projects,
        "primary_bdd_project": bdd_projects[0]["path"] if bdd_projects else "",
        "frontend_dirs": [d for d in package_jsons if d != "."] or package_jsons,
        "primary_frontend_dir": primary_web,
        "frontend_enabled": bool(primary_web),
        "dockerfiles": dockerfiles,
        "compose_files": compose_files,
        "running_containers": containers,
        **api_meta,
        **db_meta,
        "detected_ai_clis": ai_clis,
        "recommended_stage0_mode": ai_clis[0] if ai_clis else "local-rag",
        "missing_deployment_inputs": [
            "deploy_target (local | remote)",
            "target_host / ssh_port / ssh_user / remote_path (required when deploy_target == 'remote')",
            "confirm db_engine / pg_container (Postgres pg_stat_statements or 'none')",
            "confirm api_port / openapi_url / dast_mode (if-running | required)",
            "confirm stage0_mode (auto | local-rag | agy | claude | codex | gemini | custom)",
        ],
    }


def _read_json(path: Path) -> Dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def apply_configuration(
    repo_root: Path,
    discovery: Dict[str, Any],
    project_name: Optional[str] = None,
    deploy_target: str = "local",
    deploy_provider: Optional[str] = None,
    deploy_command: str = "",
    post_deploy_health_url: str = "",
    env_name: str = "",
    target_host: str = "localhost",
    ssh_port: int = 22,
    ssh_user: str = "",
    remote_path: str = "",
    api_port: Optional[int] = None,
    web_port: int = 8080,
    health_path: Optional[str] = None,
    openapi_url: Optional[str] = None,
    dast_mode: str = "if-running",
    prometheus_url: str = "http://localhost:9090",
    loki_url: str = "http://localhost:3100",
    grafana_url: str = "http://localhost:3000",
    tempo_url: str = "http://localhost:3200",
    no_frontend: bool = False,
    db_engine: Optional[str] = None,
    pg_container: Optional[str] = None,
    pg_user: Optional[str] = None,
    pg_db: Optional[str] = None,
    stage0_mode: str = "auto",
    stage0_cmd: str = "",
    require_external_cli: bool = False,
) -> Dict[str, str]:
    """Writes devsecops.config.json, deployments/deploy/deploy.config.json, and updates prometheus.yml."""
    repo_root = repo_root.resolve()
    eff_name = project_name or discovery.get("project_name") or repo_root.name
    eff_sln = discovery.get("primary_solution", "")
    eff_bdd = discovery.get("primary_bdd_project", "")
    eff_arch = discovery.get("primary_architecture_project", "")
    eff_web = "" if no_frontend else discovery.get("primary_frontend_dir", "")

    eff_port = int(api_port if api_port is not None else discovery.get("detected_api_port", 5000))
    eff_health_path = health_path or str(discovery.get("detected_health_path", "/health"))
    if not eff_health_path.startswith("/"):
        eff_health_path = "/" + eff_health_path
    eff_openapi_path = str(discovery.get("detected_openapi_path", "/swagger/v1/swagger.json"))
    eff_health = f"http://localhost:{eff_port}{eff_health_path}"
    eff_openapi = openapi_url or f"http://host.docker.internal:{eff_port}{eff_openapi_path}"

    eff_db_engine = db_engine if db_engine is not None else str(discovery.get("detected_db_engine", "none"))
    eff_pg_ctr = pg_container if pg_container is not None else str(discovery.get("detected_pg_container", ""))
    eff_pg_user = pg_user or str(discovery.get("detected_pg_user", "postgres"))
    eff_pg_db = pg_db or str(discovery.get("detected_pg_db", "appdb"))
    eff_compose = discovery["compose_files"][0] if discovery.get("compose_files") else "docker-compose.yml"

    devsecops_path = repo_root / "ai-automations" / "rules" / "devsecops.config.json"
    devsecops = _read_json(devsecops_path)
    devsecops.update(
        {
            "project_name": eff_name,
            "solution_path": eff_sln,
            "bdd_project_path": eff_bdd,
            "architecture_project_path": eff_arch,
            "frontend_path": eff_web,
            "frontend_enabled": bool(eff_web),
            "build_command": f'dotnet build "{eff_sln}" --nologo' if eff_sln else "",
            "feature_test_command": (
                f'dotnet test "{eff_bdd}" --nologo'
                if eff_bdd
                else (f'dotnet test "{eff_sln}" --nologo' if eff_sln else "")
            ),
            "full_test_command": f'dotnet test "{eff_sln}" --nologo' if eff_sln else "",
            "coverage_threshold": float(devsecops.get("coverage_threshold", 90.0)),
            "coverage_threshold_min": float(devsecops.get("coverage_threshold_min", 90.0)),
            "coverage_exclude": devsecops.get("coverage_exclude", ["*Tests*", "*.Tests", "*.BDD*", "*.Architecture*"]),
            "banned_csharp_imports": devsecops.get("banned_csharp_imports", ["TechTalk.SpecFlow"]),
            "banned_typescript_imports": devsecops.get("banned_typescript_imports", ["moment"]),
            "layer_boundaries": devsecops.get(
                "layer_boundaries",
                {
                    "domain_markers": ["/Domain/", ".Domain/"],
                    "forbidden_domain_imports": [
                        "Microsoft.EntityFrameworkCore",
                        "Microsoft.AspNetCore",
                        "Npgsql",
                        "Dapper",
                    ],
                },
            ),
            "tailwind_v4_no_legacy_config": devsecops.get("tailwind_v4_no_legacy_config", True),
            "health_url": eff_health,
            "openapi_url": eff_openapi,
            "dast_mode": dast_mode,
            "prometheus_url": prometheus_url,
            "loki_url": loki_url,
            "grafana_url": grafana_url,
            "tempo_url": tempo_url,
            "db_engine": eff_db_engine,
            "pg_container": eff_pg_ctr,
            "pg_user": eff_pg_user,
            "pg_db": eff_pg_db,
            "stage0_runner": {
                "mode": stage0_mode,
                "command": stage0_cmd,
                "require_external_cli": bool(require_external_cli),
            },
            "sca_severity": devsecops.get("sca_severity", "HIGH,CRITICAL"),
            "sca_command": devsecops.get("sca_command", ""),
            "oss_tools": devsecops.get(
                "oss_tools",
                {
                    "use_docker_fallbacks": False,
                    "enable_gitleaks": True,
                    "enable_devskim": True,
                    "enable_osv_scanner": True,
                    "enable_syft_sbom": True,
                    "enable_grype": True,
                    "enable_stryker_mutation": False,
                    "stryker_threshold_break": 80.0,
                    "enable_nuclei": False,
                },
            ),
            "observability": {
                "always_use_grafana": True,
                "always_use_loki": True,
                "always_use_prometheus": True,
            },
        }
    )
    devsecops_path.parent.mkdir(parents=True, exist_ok=True)
    devsecops_path.write_text(json.dumps(devsecops, indent=2) + "\n", encoding="utf-8")

    deploy_cfg_path = repo_root / "deployments" / "deploy" / "deploy.config.json"
    deploy_cfg = _read_json(deploy_cfg_path)
    eff_provider = deploy_provider or (
        "docker-compose-local"
        if deploy_target == "local"
        else ("custom-command" if deploy_command else "docker-compose-ssh")
    )
    environments = dict(deploy_cfg.get("environments") or {})
    if env_name:
        environments[env_name] = {
            "deploy_provider": eff_provider,
            "deploy_command": deploy_command,
            "post_deploy_health_url": post_deploy_health_url,
            "target_host": target_host,
            "ssh_port": int(ssh_port),
            "ssh_user": ssh_user,
            "remote_path": remote_path or f"/opt/{eff_name.lower()}",
        }
    deploy_cfg.update(
        {
            "project_name": eff_name,
            "deploy_target": deploy_target,
            "deploy_provider": eff_provider,
            "deploy_command": deploy_command,
            "post_deploy_health_url": post_deploy_health_url,
            "target_host": target_host,
            "ssh_port": int(ssh_port),
            "ssh_user": ssh_user,
            "remote_path": remote_path or f"/opt/{eff_name.lower()}",
            "compose_file": eff_compose,
            "observability_compose_file": "ai-automations/observability/docker-compose.observability.yml",
            "api_service": deploy_cfg.get("api_service", "api"),
            "api_port": eff_port,
            "web_port": int(web_port),
            "health_path": eff_health_path,
            "health_url": eff_health,
            "db_engine": eff_db_engine,
            "pg_container": eff_pg_ctr,
            "pg_user": eff_pg_user,
            "pg_db": eff_pg_db,
            "prometheus_url": prometheus_url,
            "loki_url": loki_url,
            "grafana_url": grafana_url,
            "tempo_url": tempo_url,
            "environments": environments,
        }
    )
    deploy_cfg_path.parent.mkdir(parents=True, exist_ok=True)
    deploy_cfg_path.write_text(json.dumps(deploy_cfg, indent=2) + "\n", encoding="utf-8")

    prom_paths = [
        repo_root / "ai-automations" / "observability" / "prometheus.yml",
        repo_root / "infrastructure" / "monitoring" / "prometheus.yml",
    ]
    updated_prom = ""
    for prom_path in prom_paths:
        if prom_path.is_file():
            content = prom_path.read_text(encoding="utf-8")
            patched = re.sub(
                r"targets:\s*\['host\.docker\.internal:\d+'\]",
                f"targets: ['host.docker.internal:{eff_port}']",
                content,
            )
            prom_path.write_text(patched, encoding="utf-8")
            updated_prom = prom_path.as_posix()

    return {
        "devsecops_config": devsecops_path.as_posix(),
        "deploy_config": deploy_cfg_path.as_posix(),
        "prometheus_config": updated_prom,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover .NET project topology and configure AI-SDLC deployment.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--discover-only", action="store_true", help="Only inspect and emit JSON topology without writing.")
    parser.add_argument("--write", action="store_true", help="Write devsecops.config.json and deploy.config.json.")
    parser.add_argument("--project-name", default=None)
    parser.add_argument("--deploy-target", default="local", help="Target name (local, remote, staging, prod, cloud)")
    parser.add_argument(
        "--deploy-provider",
        choices=[
            "docker-compose-local",
            "docker-compose-ssh",
            "gcp-cloud-run",
            "aws-ecs",
            "azure-container-apps",
            "kubernetes-helm",
            "custom-command",
        ],
        default=None,
        help="Stage 3 deployment provider (local Compose, SSH VM, or GCP/AWS/Azure/K8s/Custom IaC)",
    )
    parser.add_argument("--deploy-command", default="", help="Command executed for cloud/higher-environment deployments")
    parser.add_argument("--post-deploy-health-url", default="", help="Public/internal readiness URL probed after cloud deploy")
    parser.add_argument("--env-name", default="", help="Optional named environment key under deploy.config.json.environments (e.g., staging, prod)")
    parser.add_argument("--target-host", default="localhost")
    parser.add_argument("--ssh-port", type=int, default=22)
    parser.add_argument("--ssh-user", default="")
    parser.add_argument("--remote-path", default="")
    parser.add_argument("--api-port", type=int, default=None)
    parser.add_argument("--web-port", type=int, default=8080)
    parser.add_argument("--health-path", default=None)
    parser.add_argument("--openapi-url", default=None)
    parser.add_argument("--dast-mode", choices=["if-running", "required"], default="if-running")
    parser.add_argument("--prometheus-url", default="http://localhost:9090")
    parser.add_argument("--loki-url", default="http://localhost:3100")
    parser.add_argument("--grafana-url", default="http://localhost:3000")
    parser.add_argument("--no-frontend", action="store_true", help="Disable frontend linting/tests even if package.json exists.")
    parser.add_argument("--db-engine", choices=["postgres", "sqlserver", "sqlite", "none"], default=None)
    parser.add_argument("--pg-container", default=None)
    parser.add_argument("--pg-user", default=None)
    parser.add_argument("--pg-db", default=None)
    parser.add_argument(
        "--stage0-mode",
        choices=["auto", "local-rag", "agy", "claude", "codex", "gemini", "custom"],
        default="auto",
    )
    parser.add_argument("--stage0-cmd", default="")
    parser.add_argument("--require-external-cli", action="store_true")
    args = parser.parse_args()

    discovery = discover_project_topology(args.repo_root)
    payload: Dict[str, Any] = {"discovery": discovery, "written": {}}
    if args.write and not args.discover_only:
        payload["written"] = apply_configuration(
            repo_root=args.repo_root,
            discovery=discovery,
            project_name=args.project_name,
            deploy_target=args.deploy_target,
            deploy_provider=args.deploy_provider,
            deploy_command=args.deploy_command,
            post_deploy_health_url=args.post_deploy_health_url,
            env_name=args.env_name,
            target_host=args.target_host,
            ssh_port=args.ssh_port,
            ssh_user=args.ssh_user,
            remote_path=args.remote_path,
            api_port=args.api_port,
            web_port=args.web_port,
            health_path=args.health_path,
            openapi_url=args.openapi_url,
            dast_mode=args.dast_mode,
            prometheus_url=args.prometheus_url,
            loki_url=args.loki_url,
            grafana_url=args.grafana_url,
            no_frontend=args.no_frontend,
            db_engine=args.db_engine,
            pg_container=args.pg_container,
            pg_user=args.pg_user,
            pg_db=args.pg_db,
            stage0_mode=args.stage0_mode,
            stage0_cmd=args.stage0_cmd,
            require_external_cli=args.require_external_cli,
        )

    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
