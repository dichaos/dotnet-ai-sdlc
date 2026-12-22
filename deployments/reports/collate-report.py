#!/usr/bin/env python3
"""Collates .NET Test Pyramid (.trx), Python Unittest JSON, Coverlet Coverage (Line + Branch),
Stryker.NET Mutation Testing, Gitleaks Secrets, Microsoft DevSkim, Opengrep/Semgrep SAST,
NuGet/npm SCA, OSV-Scanner, Syft CycloneDX SBOM, Grype, Zero-Copyleft License Audit,
.NET LTS Dependency Freshness, OWASP ZAP & Nuclei DAST, and Grafana/Loki/Prometheus/Tempo/Alloy
topology into a unified self-contained HTML Release Quality Gate Report + Markdown Step Summary.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
import webbrowser
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


def _load_json(path: Path) -> Dict[str, Any]:
    """Reads UTF-8 or UTF-8-BOM JSON cleanly (handles Windows PowerShell Out-File BOM)."""
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def classify_test_pyramid_tier(test_name: str, container_or_class: str = "") -> str:
    """Maps any .NET / Frontend / Python test into a strict 4-tier pyramid bucket."""
    hay = f"{test_name} {container_or_class}".lower()
    if any(tok in hay for tok in ("architecture", "archtest", "netarchtest", "layerboundary", "sa1402")):
        return "architecture"
    if any(tok in hay for tok in ("feature", "bdd", "reqnroll", "scenario", "acceptance", "e2e", "playwright")):
        return "bdd"
    if any(
        tok in hay
        for tok in (
            "integration",
            "webapplicationfactory",
            "testcontainers",
            "controllertests",
            "endpointstests",
            "efcoretests",
            "contracttests",
            "querytests",
            "commandtests",
        )
    ):
        return "integration"
    return "unit"


def parse_trx_reports(search_dir: Path) -> Dict[str, Any]:
    trx_files = sorted(search_dir.rglob("*.trx"))
    summary: Dict[str, Any] = {
        "files": [f.name for f in trx_files],
        "total": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "tiers": {"unit": 0, "integration": 0, "architecture": 0, "bdd": 0},
        "failed_cases": [],
    }
    ns = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    for trx in trx_files:
        try:
            root = ET.fromstring(trx.read_text(encoding="utf-8-sig", errors="ignore"))
        except ET.ParseError:
            continue

        test_meta: Dict[str, str] = {}
        for unit_def in root.findall(".//trx:UnitTest", ns):
            tid = unit_def.attrib.get("id", "")
            storage = unit_def.attrib.get("storage", "")
            tm = unit_def.find(".//trx:TestMethod", ns)
            cls_name = tm.attrib.get("className", "") if tm is not None else ""
            test_meta[tid] = f"{cls_name} {storage}"

        for res in root.findall(".//trx:UnitTestResult", ns):
            outcome = res.attrib.get("outcome", "")
            tname = res.attrib.get("testName", "")
            tid = res.attrib.get("testId", "")
            meta = test_meta.get(tid, "")
            summary["total"] += 1
            tier = classify_test_pyramid_tier(tname, meta)
            summary["tiers"][tier] += 1
            if outcome == "Passed":
                summary["passed"] += 1
            elif outcome in ("Failed", "Error", "Timeout"):
                summary["failed"] += 1
                summary["failed_cases"].append({"name": tname, "outcome": outcome, "tier": tier})
            else:
                summary["skipped"] += 1
    return summary


def parse_python_unittest_results(search_dir: Path) -> Dict[str, Any]:
    data = _load_json(search_dir / "unittest-results.json")
    if not data:
        return {}
    return {
        "total": int(data.get("total", 0)),
        "passed": int(data.get("passed", 0)),
        "failed": int(data.get("failed", 0)),
        "errors": int(data.get("errors", 0)),
        "skipped": int(data.get("skipped", 0)),
        "duration_seconds": float(data.get("duration_seconds", 0.0)),
        "cases": data.get("cases", []),
    }


def evaluate_release_gate(
    trx: Dict[str, Any],
    py_tests: Dict[str, Any],
    cov: Dict[str, Any],
    stryker: Dict[str, Any],
    gitleaks: Dict[str, Any],
    devskim: Dict[str, Any],
    sca: Dict[str, Any],
    osv: Dict[str, Any],
    grype: Dict[str, Any],
    lic: Dict[str, Any],
    sast: Dict[str, Any],
    zap: Dict[str, Any],
    nuclei: Dict[str, Any],
    sbom: Dict[str, Any] | None = None,
    vitest: Dict[str, Any] | None = None,
    iac: Dict[str, Any] | None = None,
    openapi_diff: Dict[str, Any] | None = None,
    allow_zero_tests: bool = False,
) -> tuple[bool, List[str]]:
    reasons: List[str] = []
    vitest_total = int((vitest or {}).get("numTotalTests", 0) or 0)
    vitest_failed = int((vitest or {}).get("numFailedTests", 0) or 0)
    total_executed = trx.get("total", 0) + (py_tests.get("total", 0) if py_tests else 0) + vitest_total

    if not allow_zero_tests and total_executed == 0:
        reasons.append("No automated tests executed (0 tests found across .NET TRX, Python, and Vitest)")
    if trx.get("failed", 0) > 0:
        reasons.append(f".NET tests failed ({trx['failed']})")
    if vitest_failed > 0:
        reasons.append(f"Frontend Vitest tests failed ({vitest_failed})")
    if py_tests and (py_tests.get("failed", 0) > 0 or py_tests.get("errors", 0) > 0):
        reasons.append(f"Python verification tests failed ({py_tests.get('failed', 0) + py_tests.get('errors', 0)})")
    if cov and not cov.get("passed", True):
        reasons.append(
            f"Coverage gate failed (line={cov.get('overall_line_coverage_pct')}%, "
            f"branch={cov.get('overall_branch_coverage_pct', 'N/A')}%)"
        )
    if stryker and not stryker.get("skipped", False) and not stryker.get("passed", True):
        reasons.append(f"Stryker.NET mutation score below threshold ({stryker.get('mutation_score_pct')}%)")
    if gitleaks and not gitleaks.get("skipped", False) and not gitleaks.get("passed", True):
        reasons.append(f"Gitleaks detected secret leak(s) or error ({gitleaks.get('finding_count', 0)})")
    if devskim and not devskim.get("skipped", False) and not devskim.get("passed", True):
        reasons.append(f"DevSkim blocking findings ({devskim.get('blocking_count', 0)})")
    if sca and not sca.get("passed", True):
        reasons.append(f"Blocking SCA vulnerabilities or scanner errors ({sca.get('blocking_count', 0)} CVEs)")
    if osv and not osv.get("skipped", False) and not osv.get("passed", True):
        reasons.append(f"OSV-Scanner CVEs or error detected ({osv.get('vulnerability_count', 0)})")
    if sbom and not sbom.get("skipped", False) and not sbom.get("passed", True):
        reasons.append("Syft CycloneDX SBOM generation failed")
    if grype and not grype.get("skipped", False) and not grype.get("passed", True):
        reasons.append(f"Grype blocking CVEs or error detected ({grype.get('blocking_count', 0)})")
    if lic and not lic.get("passed", True):
        reasons.append(f"Forbidden copyleft licenses ({lic.get('forbidden_copyleft_count', 0)})")
    if sast and not sast.get("skipped", False) and sast.get("results"):
        errors = [r for r in sast["results"] if r.get("extra", {}).get("severity", "").upper() == "ERROR"]
        if errors:
            reasons.append(f"Opengrep/Semgrep ERROR findings ({len(errors)})")
    if zap and not zap.get("skipped", False):
        high_med = [
            alert
            for site in zap.get("site", [])
            for alert in site.get("alerts", [])
            if str(alert.get("riskdesc", "")).startswith(("High", "Medium"))
        ]
        if high_med:
            reasons.append(f"OWASP ZAP High/Medium findings ({len(high_med)})")
    if nuclei and not nuclei.get("skipped", False) and not nuclei.get("passed", True):
        reasons.append(f"Nuclei blocking findings ({nuclei.get('blocking_count', 0)})")
    if iac and not iac.get("skipped", False) and not iac.get("passed", True):
        reasons.append(f"Trivy IaC/Dockerfile misconfigurations ({iac.get('blocking_count', 0)} HIGH/CRITICAL)")
    if openapi_diff and not openapi_diff.get("skipped", False) and not openapi_diff.get("passed", True):
        reasons.append(f"OpenAPI breaking contract changes ({openapi_diff.get('breaking_count', 0)})")
    return len(reasons) == 0, reasons


def collate_release_report(
    report_dir: Path,
    repo_root: Path | None = None,
    project_name: str = "",
    allow_zero_tests: bool = False,
) -> str:
    report_dir = report_dir.resolve()
    root = repo_root.resolve() if repo_root else report_dir.parents[2] if len(report_dir.parents) >= 3 else Path.cwd()
    dev_cfg = _load_json(root / "ai-automations" / "rules" / "devsecops.config.json")
    dep_cfg = _load_json(root / "deployments" / "deploy" / "deploy.config.json")

    eff_name = project_name or dev_cfg.get("project_name") or dep_cfg.get("project_name") or root.name
    trx = parse_trx_reports(report_dir)
    py_tests = parse_python_unittest_results(report_dir)
    cov = _load_json(report_dir / "coverage-summary.json")
    stryker = _load_json(report_dir / "stryker-report.json")
    gitleaks = _load_json(report_dir / "gitleaks-report.json")
    devskim = _load_json(report_dir / "devskim-report.json")
    sca = _load_json(report_dir / "sca-report.json")
    osv = _load_json(report_dir / "osv-report.json")
    sbom_sum = _load_json(report_dir / "sbom-summary.json")
    if not sbom_sum and (report_dir / "sbom.cdx.json").is_file():
        cdx = _load_json(report_dir / "sbom.cdx.json")
        sbom_sum = {"skipped": False, "passed": True, "spec_version": cdx.get("specVersion", "1.5"), "component_count": len(cdx.get("components") or [])}
    grype = _load_json(report_dir / "grype-report.json")
    lic = _load_json(report_dir / "license-report.json")
    deps = _load_json(report_dir / "dependency-report.json")
    sast = _load_json(report_dir / "semgrep-report.json")
    zap = _load_json(report_dir / "zap-report.json") or _load_json(report_dir / "zap-api-report.json")
    nuclei = _load_json(report_dir / "nuclei-report.json")
    iac = _load_json(report_dir / "iac-report.json")
    openapi_diff = _load_json(report_dir / "openapi-diff-report.json")
    oxlint = _load_json(report_dir / "oxlint-report.json")
    vitest = _load_json(report_dir / "vitest-results.json")

    gate_passed, reasons = evaluate_release_gate(
        trx,
        py_tests,
        cov,
        stryker,
        gitleaks,
        devskim,
        sca,
        osv,
        grype,
        lic,
        sast,
        zap,
        nuclei,
        sbom=sbom_sum,
        vitest=vitest,
        iac=iac,
        openapi_diff=openapi_diff,
        allow_zero_tests=allow_zero_tests,
    )
    gate_label = "Release Gate: PASSED" if gate_passed else "Release Gate: FAILED"
    gate_color = "#10b981" if gate_passed else "#ef4444"
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def _badge(ok: bool | None, label_ok: str = "PASS", label_bad: str = "FAIL", skipped: bool = False) -> str:
        if skipped:
            return '<span class="badge skip">SKIPPED</span>'
        if ok is None:
            return '<span class="badge neutral">N/A</span>'
        return f'<span class="badge {"pass" if ok else "fail"}">{label_ok if ok else label_bad}</span>'

    def _row_status(data: Dict[str, Any], ok_override: bool | None = None) -> str:
        if not data:
            return _badge(None)
        if data.get("skipped"):
            return _badge(None, skipped=True)
        return _badge(data.get("passed", True) if ok_override is None else ok_override)

    def _status_text(data: Dict[str, Any], ok_override: bool | None = None) -> str:
        if not data:
            return "N/A"
        if data.get("skipped"):
            return "SKIPPED"
        ok = data.get("passed", True) if ok_override is None else ok_override
        return "PASS" if ok else "FAIL"

    sast_count = len(sast.get("results", [])) if sast else 0
    total_tests = trx["total"] + (py_tests.get("total", 0) if py_tests else 0) + int(vitest.get("numTotalTests", 0) or 0)
    passed_tests = trx["passed"] + (py_tests.get("passed", 0) if py_tests else 0) + int(vitest.get("numPassedTests", 0) or 0)

    sbom_count = sbom_sum.get("component_count", 0) if sbom_sum and not sbom_sum.get("skipped") else "N/A"
    mutation_val = f"{stryker.get('mutation_score_pct', 'N/A')}%" if stryker and not stryker.get("skipped") else "SKIPPED"
    secrets_count = gitleaks.get("finding_count", 0) if gitleaks and not gitleaks.get("skipped") else "SKIPPED"
    branch_cov_text = (
        f" &bull; Branch: {cov.get('overall_branch_coverage_pct')}%"
        if cov and cov.get("total_branches", 0) > 0
        else ""
    )

    oss_matrix_rows = [
        ("SAST / Architecture", "Semgrep / Opengrep", _row_status(sast, ok_override=(sast_count == 0) if sast else None), _status_text(sast, ok_override=(sast_count == 0) if sast else None), f"{sast_count} findings", sast.get("reason", "OWASP Top 10 + SOLID + Custom Rules")),
        ("SAST (C# Roslyn/SARIF)", "Microsoft DevSkim (MIT)", _row_status(devskim), _status_text(devskim), f"{devskim.get('finding_count', 0)} findings ({devskim.get('blocking_count', 0)} err)" if devskim and not devskim.get("skipped") else "0", devskim.get("reason", "Microsoft.CST.DevSkim.CLI")),
        ("Secrets Detection", "Gitleaks (MIT)", _row_status(gitleaks), _status_text(gitleaks), f"{secrets_count} leaks" if isinstance(secrets_count, int) else "N/A", gitleaks.get("error") or gitleaks.get("reason", "Repo & history secret scan")),
        ("Mutation Testing", "Stryker.NET (Apache-2.0)", _row_status(stryker), _status_text(stryker), mutation_val, stryker.get("reason", f"Killed={stryker.get('killed', 0)}, Survived={stryker.get('survived', 0)}")),
        ("SCA (.NET / npm)", "dotnet list --vulnerable / npm audit", _row_status(sca), _status_text(sca), f"{sca.get('blocking_count', 0)} blocking CVEs" if sca else "N/A", "NuGet & npm advisory check"),
        ("SCA Lockfile DB", "Google OSV-Scanner (Apache-2.0)", _row_status(osv), _status_text(osv), f"{osv.get('vulnerability_count', 0)} vulns" if osv and not osv.get("skipped") else "N/A", osv.get("error") or osv.get("reason", "Google OSV advisory DB")),
        ("SBOM Generator", "Anchore Syft (CycloneDX)", _row_status(sbom_sum), _status_text(sbom_sum), f"{sbom_count} components" if sbom_sum and not sbom_sum.get("skipped") else "N/A", sbom_sum.get("error") or sbom_sum.get("reason", f"CycloneDX v{sbom_sum.get('spec_version', '1.5')}")),
        ("SBOM / FS Vuln Scan", "Anchore Grype (Apache-2.0)", _row_status(grype), _status_text(grype), f"{grype.get('blocking_count', 0)} blocking / {grype.get('total_matches', 0)} total" if grype and not grype.get("skipped") else "N/A", grype.get("error") or grype.get("reason", "Scans generated CycloneDX SBOM")),
        ("License Compliance", "Zero-Copyleft Transitive Auditor", _row_status(lic), _status_text(lic), f"{lic.get('forbidden_copyleft_count', 0)} copyleft ({lic.get('total_packages_audited', 0)} pkgs)" if lic else "N/A", "Audits SBOM + NuGet lockfiles + npm transitive graphs"),
        ("Lifecycle & LTS", ".NET EOL & Outdated Auditor", _row_status(deps), _status_text(deps), f"{(deps.get('summary') or {}).get('nuget_outdated_count', 0)} outdated" if deps else "N/A", f"Frameworks: {', '.join(deps.get('target_frameworks', [])) or 'N/A'}"),
        ("DAST (OpenAPI)", "OWASP ZAP", _row_status(zap, ok_override=True if zap and not zap.get("skipped") and not any("ZAP" in r for r in reasons) else None), _status_text(zap, ok_override=True if zap and not zap.get("skipped") and not any("ZAP" in r for r in reasons) else None), str(len(zap.get("site", [])) if zap and not zap.get("skipped") else 0) + " sites", zap.get("reason", str(dev_cfg.get("openapi_url", "")))),
        ("DAST (Surface)", "ProjectDiscovery Nuclei (MIT)", _row_status(nuclei), _status_text(nuclei), f"{nuclei.get('finding_count', 0)} findings" if nuclei and not nuclei.get("skipped") else "N/A", nuclei.get("reason", "HTTP template security probes")),
        ("IaC / Dockerfile", "Trivy Config (Apache-2.0)", _row_status(iac), _status_text(iac), f"{iac.get('blocking_count', 0)} HIGH/CRIT" if iac and not iac.get("skipped") else "N/A", iac.get("error") or iac.get("reason", "Dockerfile, Compose, Helm & Terraform scan")),
        ("API Contract Diff", "OpenAPI Breaking-Change Gate", _row_status(openapi_diff), _status_text(openapi_diff), f"{openapi_diff.get('breaking_count', 0)} breaking" if openapi_diff and not openapi_diff.get("skipped") else "N/A", openapi_diff.get("reason", "oasdiff / built-in OpenAPI 3 breaking-change check")),
        ("Frontend Lint", "Oxlint (--deny-warnings)", _row_status(oxlint) if oxlint else _badge(None), _status_text(oxlint) if oxlint else "N/A", "Checked" if oxlint else "No SPA", "Runs automatically when frontend_path is set"),
    ]
    matrix_html = "".join(
        f"<tr><td>{html.escape(cat)}</td><td><strong>{html.escape(tool)}</strong></td><td>{badge}</td>"
        f"<td><code>{html.escape(str(metric))}</code></td><td>{html.escape(str(note))}</td></tr>"
        for cat, tool, badge, _st, metric, note in oss_matrix_rows
    )

    cov_rows = "".join(
        f"<tr><td>{html.escape(str(a.get('assembly')))}</td>"
        f"<td>{a.get('lines_covered')}/{a.get('lines_total')}</td>"
        f"<td><strong>{a.get('line_coverage_pct')}%</strong></td>"
        f"<td>{a.get('branch_coverage_pct', 'N/A')}%</td></tr>"
        for a in cov.get("assemblies", [])
    )

    py_rows = "".join(
        f"<tr><td><code>{html.escape(str(c.get('id', '')))}</code></td>"
        f"<td><span class='badge {str(c.get('status', '')).lower()}'>{html.escape(str(c.get('status', '')))}</span></td>"
        f"<td>{c.get('duration_ms', 0)} ms</td></tr>"
        for c in py_tests.get("cases", [])
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(eff_name)} — AI-SDLC Release & Test Report</title>
  <style>
    :root {{ --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; --border: #334155; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 24px; line-height: 1.5; }}
    .container {{ max-width: 1220px; margin: 0 auto; }}
    .banner {{ background: {gate_color}; color: #fff; padding: 20px 24px; border-radius: 12px; display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; }}
    .banner h1 {{ margin: 0; font-size: 1.5rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }}
    .card h2 {{ margin: 0 0 8px 0; font-size: 0.92rem; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }}
    .metric {{ font-size: 1.8rem; font-weight: 700; }}
    .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .pass {{ background: #065f46; color: #a7f3d0; }}
    .fail {{ background: #7f1d1d; color: #fecaca; }}
    .error {{ background: #7f1d1d; color: #fecaca; }}
    .skip {{ background: #78350f; color: #fde68a; }}
    .neutral {{ background: #334155; color: #cbd5e1; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); font-size: 0.88rem; }}
    th {{ color: var(--muted); font-weight: 600; }}
    code {{ color: #93c5fd; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="banner">
      <div>
        <h1>{html.escape(eff_name)} — {gate_label}</h1>
        <div>Generated: {generated_at}</div>
      </div>
      <div>{"All mandatory quality & security gates passed." if gate_passed else html.escape("; ".join(reasons))}</div>
    </div>

    <div class="grid">
      <div class="card">
        <h2>Tests Executed</h2>
        <div class="metric">{passed_tests} / {total_tests}</div>
        <div>.NET TRX: {trx["passed"]}/{trx["total"]} &bull; Python: {py_tests.get("passed", 0)}/{py_tests.get("total", 0)}</div>
      </div>
      <div class="card">
        <h2>Line &amp; Branch Coverage</h2>
        <div class="metric">{cov.get("overall_line_coverage_pct", "N/A")}%</div>
        <div>{_badge(cov.get("passed") if cov else None)} (Min: {cov.get("min_threshold_pct", 90)}%){branch_cov_text}</div>
      </div>
      <div class="card">
        <h2>Mutation (Stryker.NET)</h2>
        <div class="metric">{html.escape(str(mutation_val))}</div>
        <div>{_row_status(stryker)}</div>
      </div>
      <div class="card">
        <h2>Secrets &amp; SAST</h2>
        <div class="metric">{html.escape(str(secrets_count))} / {sast_count}</div>
        <div>Gitleaks {_row_status(gitleaks)} &bull; DevSkim {_row_status(devskim)}</div>
      </div>
      <div class="card">
        <h2>SBOM &amp; Supply Chain</h2>
        <div class="metric">{html.escape(str(sbom_count))} pkgs</div>
        <div>OSV {_row_status(osv)} &bull; Grype {_row_status(grype)} &bull; Lic {_row_status(lic)}</div>
      </div>
    </div>

    <div class="card" style="margin-bottom: 24px;">
      <h2>Open-Source DevSecOps Toolchain Matrix</h2>
      <table>
        <thead><tr><th>Stage / Pillar</th><th>OSS Tool</th><th>Status</th><th>Metric</th><th>Details</th></tr></thead>
        <tbody>{matrix_html}</tbody>
      </table>
    </div>

    <div class="card" style="margin-bottom: 24px;">
      <h2>4-Tier .NET Test Pyramid Breakdown</h2>
      <table>
        <thead><tr><th>Tier</th><th>.NET Tests Count</th><th>Notes</th></tr></thead>
        <tbody>
          <tr><td>4. BDD / Reqnroll / E2E</td><td>{trx["tiers"]["bdd"]}</td><td>Black-box scenarios locked at Gate 1</td></tr>
          <tr><td>3. Architecture Tests</td><td>{trx["tiers"]["architecture"]}</td><td>NetArchTest.Rules / Roslyn / SA1402 boundary verification</td></tr>
          <tr><td>2. Integration / Contract</td><td>{trx["tiers"]["integration"]}</td><td>WebApplicationFactory / EF Core / Testcontainers</td></tr>
          <tr><td>1. Unit Tests</td><td>{trx["tiers"]["unit"]}</td><td>Pure domain logic &amp; Stryker.NET mutation target</td></tr>
        </tbody>
      </table>
    </div>

    <div class="card" style="margin-bottom: 24px;">
      <h2>Observability &amp; Deployment Topology (Grafana + Loki + Prometheus + Tempo + Alloy OTLP)</h2>
      <table>
        <tbody>
          <tr><th>Deploy Target</th><td>{html.escape(str(dep_cfg.get("deploy_target", "local")))} ({html.escape(str(dep_cfg.get("target_host", "localhost")))}) &bull; DB Engine: <code>{html.escape(str(dev_cfg.get("db_engine", "postgres")))}</code></td></tr>
          <tr><th>Grafana</th><td><code>{html.escape(str(dev_cfg.get("grafana_url", "http://localhost:3000")))}</code></td></tr>
          <tr><th>Loki (Logs)</th><td><code>{html.escape(str(dev_cfg.get("loki_url", "http://localhost:3100")))}</code></td></tr>
          <tr><th>Prometheus (Metrics)</th><td><code>{html.escape(str(dev_cfg.get("prometheus_url", "http://localhost:9090")))}</code></td></tr>
          <tr><th>Tempo (Traces)</th><td><code>{html.escape(str(dev_cfg.get("tempo_url", "http://localhost:3200")))}</code></td></tr>
          <tr><th>Grafana Alloy (OTLP)</th><td><code>http://localhost:4317</code> (gRPC) / <code>http://localhost:4318</code> (HTTP)</td></tr>
          <tr><th>OpenAPI DAST Target</th><td><code>{html.escape(str(dev_cfg.get("openapi_url", "N/A")))}</code> (mode=<code>{html.escape(str(dev_cfg.get("dast_mode", "if-running")))}</code>)</td></tr>
        </tbody>
      </table>
    </div>

    {f'''<div class="card" style="margin-bottom: 24px;">
      <h2>Cobertura Per-Assembly Coverage</h2>
      <table><thead><tr><th>Assembly</th><th>Lines</th><th>Line %</th><th>Branch %</th></tr></thead><tbody>{cov_rows}</tbody></table>
    </div>''' if cov_rows else ""}

    {f'''<div class="card" style="margin-bottom: 24px;">
      <h2>Python Verification Test Cases ({py_tests.get("passed", 0)}/{py_tests.get("total", 0)} Passed in {py_tests.get("duration_seconds", 0):.2f}s)</h2>
      <table><thead><tr><th>Test Case</th><th>Status</th><th>Duration</th></tr></thead><tbody>{py_rows}</tbody></table>
    </div>''' if py_rows else ""}
  </div>
</body>
</html>
"""

    report_dir.mkdir(parents=True, exist_ok=True)
    out_file = report_dir / "release-report.html"
    out_file.write_text(html_doc, encoding="utf-8")

    # Emit Markdown summary for GitHub Actions $GITHUB_STEP_SUMMARY
    md_lines = [
        f"## {eff_name} — {gate_label}",
        f"- **Generated:** {generated_at}",
        f"- **Tests Passed:** `{passed_tests} / {total_tests}` (.NET TRX: `{trx['passed']}/{trx['total']}`, Python: `{py_tests.get('passed', 0)}/{py_tests.get('total', 0)}`)",
        f"- **Line Coverage:** `{cov.get('overall_line_coverage_pct', 'N/A')}%` (Branch: `{cov.get('overall_branch_coverage_pct', 'N/A')}%`)",
    ]
    if reasons:
        md_lines.append(f"- **Blocking Reasons:** {'; '.join(reasons)}")
    md_lines.extend(
        [
            "",
            "| Stage / Pillar | OSS Tool | Status | Metric |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )
    for cat, tool, _badge_html, st_txt, metric, _note in oss_matrix_rows:
        md_lines.append(f"| {cat} | {tool} | **{st_txt}** | `{metric}` |")
    (report_dir / "release-summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    if report_dir.parent.name == "reports" or report_dir.name[:4].isdigit():
        latest = report_dir.parent / "latest-release.html"
        latest.write_text(html_doc, encoding="utf-8")

    print(f"[REPORT] Generated {out_file} ({gate_label})")
    return out_file.as_posix()


def main() -> int:
    parser = argparse.ArgumentParser(description="Collate AI-SDLC QA/Security/OSS/Coverage artifacts into HTML report.")
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--project-name", default="")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--fail-on-gate", action="store_true")
    parser.add_argument("--allow-zero-tests", action="store_true")
    args = parser.parse_args()

    out_file = collate_release_report(
        args.report_dir,
        repo_root=args.repo_root,
        project_name=args.project_name,
        allow_zero_tests=args.allow_zero_tests,
    )
    if args.open and out_file:
        webbrowser.open(Path(out_file).resolve().as_uri())
    if args.fail_on_gate and out_file and Path(out_file).is_file():
        text = Path(out_file).read_text(encoding="utf-8", errors="ignore")
        if "Release Gate: FAILED" in text:
            print("[FAILED] Release Quality Gate evaluated to FAILED.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
