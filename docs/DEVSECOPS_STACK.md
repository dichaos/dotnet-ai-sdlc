# Open-Source .NET DevSecOps & 3-Pillar Observability Stack

Every security, quality, and compliance tool in `dotnet-ai-sdlc` is **free open-source software** with **version-pinned container images**, **fail-closed error handling**, and unified reporting into `deployments/reports/latest-release.html` and `release-summary.md`.

---

## 1. Complete OSS Toolchain Matrix

| Stage / Pillar | Free OSS Tooling | License | Report Artifact in `release-report.html` | Why It Is Here |
| :--- | :--- | :--- | :--- | :--- |
| **Pre-Write AST Guard** | Tree-Sitter (`pre_write_ast_gate.py`) | MIT | Blocks bad edits before disk write | Sub-12ms `SA1402`, layer boundaries, CQRS & DIP enforcement (Antigravity + Claude Code schemas) |
| **SAST (OWASP + SOLID)** | **Semgrep** (`1.189.0`) / **Opengrep** | LGPL | `semgrep-report.json` | Full `p/owasp-top-ten` + `p/security-audit` + `csharp-solid-rules.yml` + `custom-architecture.yml` parity |
| **SAST (C# Native)** | **Microsoft DevSkim** | MIT | `devskim-report.json` | C#-specific crypto/injection SARIF analysis |
| **Secrets Scanning** | **Gitleaks** (`v8.30.1`) | MIT | `gitleaks-report.json` | Repo + Git history credential leak gate (fails on any finding) |
| **.NET Quality & Arch** | **Roslyn** + **NetArchTest.Rules** | MIT | `Directory.Build.props` + `.trx` | `TreatWarningsAsErrors=true`, active `CA1001`/`CA1501`/`CA1502`/`CA1506`, `RestorePackagesWithLockFile=true` |
| **Coverage** | **Coverlet** + `check-coverage.py` + `diff-cover` | MIT | `coverage-summary.json` | Per-assembly line (`>=90%`) & branch coverage; blocks vacuous empty-assembly passes |
| **Mutation Testing** | **Stryker.NET** (`--since` PR diff) | Apache-2.0 | `stryker-report.json` | Catches weak assertions by mutating logic and checking surviving mutants |
| **Native SCA** | `dotnet list --vulnerable` + `npm audit` | MIT | `sca-report.json` | Transitive NuGet & npm `HIGH/CRITICAL` CVE gate (fails closed on network error) |
| **Lockfile Advisory DB** | **Google OSV-Scanner** (`v2.7.1`) | Apache-2.0 | `osv-report.json` | Multi-ecosystem lockfile CVE matching against Google's OSV database |
| **SBOM & Vuln Match** | **Anchore Syft** (`v1.58.0`) + **Grype** (`v0.122.1`) | Apache-2.0 | `sbom.cdx.json`, `grype-report.json` | Generates CycloneDX SBOM and scans all transitive artifacts |
| **License Compliance** | `run-license-check.py` | MIT | `license-report.json` | Audits **full transitive** CycloneDX SBOM + `packages.lock.json` + `project.assets.json` + `package-lock.json` (blocks GPL/AGPL) |
| **Lifecycle & LTS** | `check_and_update_dependencies.py` | MIT | `dependency-report.json` | Checks `.NET` EOL dates, NuGet/npm outdated packages, and Dockerfile base images |
| **DAST (Live API)** | **OWASP ZAP** (`2.16.1`) + **Nuclei** (`v3.11.1`) | Apache-2.0 / MIT | `zap-report.json`, `nuclei-report.json` | OpenAPI DAST with optional `ZAP_AUTH_HEADER_VALUE` authenticated scanning |
| **Local CI Runners** | **`nektos/act`** & **Woodpecker CI** | MIT / Apache-2.0 | `.github/workflows/ai-sdlc-ci-gate.yml` | Identical local & GitHub Actions execution (Linux + Windows parity + live `.NET` smoke test) |

---

## 2. Fail-Closed Guarantees & Strict CI Mode

- **`AI_SDLC_STRICT_CI=true`** (enabled by default in GitHub Actions): Missing mandatory security scanners (`gitleaks`, `osv-scanner`, `syft`, `grype`, `semgrep`) fail the build rather than silently marking `SKIPPED`.
- **No Silent Scanner Outages:** Subprocess crashes or unreachable advisory APIs fail closed in `run-oss-security-tools.py` and `run-sca-scan.py`.
- **No Zero-Test Vacuous Passes:** `collate-report.py --fail-on-gate` fails if `0` automated tests executed, and `check-coverage.py` fails if all assemblies were excluded.
- **Live `.NET` Template Smoke Test:** Every push runs `ai-automations/scripts/run_dotnet_template_smoke.py` in GitHub Actions to prove `Directory.Build.props`, `install.py`, Coverlet line+branch coverage, transitive license auditing, and `collate-report.py` pass on a real `.NET` solution.

---

## 3. Always-On 3-Pillar Observability Stack

Boot locally with:
```bash
docker compose -f ai-automations/observability/docker-compose.observability.yml up -d
```

| Service | Local Endpoint (Bound to `127.0.0.1`) | Role & Hardening |
| :--- | :--- | :--- |
| **Grafana** | `http://127.0.0.1:3000` (`admin` / `local-dev-admin`) | Pre-provisioned dashboards + TraceID cross-linking between Loki and Tempo |
| **Loki 3.x** | `http://127.0.0.1:3100` | Structured logs with `compactor.retention_enabled: true` (`720h` disk-safe retention) |
| **Prometheus** | `http://127.0.0.1:9090` | Persistent TSDB volume (`15d` / `2GB` retention cap) + Golden Signal alerts |
| **Grafana Tempo** | `http://127.0.0.1:3200` | OTLP distributed traces (`168h` retention) linked directly to Loki error logs |
| **Grafana Alloy** | `127.0.0.1:4317` (gRPC) / `4318` (HTTP) | Unified OTLP collector routing Metrics -> Prometheus, Logs -> Loki, Traces -> Tempo |
| **Postgres Exporter** | `http://127.0.0.1:9187` | Database metrics paired with `pg_stat_statements` slow-query SRE triage |

Wire your `.NET` API using `ai-automations/templates/dotnet/Logging/OpenTelemetryExtensions.cs` or `LokiLoggerConfigurationExtensions.cs`.
