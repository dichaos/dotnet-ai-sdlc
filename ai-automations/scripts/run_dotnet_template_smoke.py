#!/usr/bin/env python3
"""Ephemeral .NET 8 Template & CI Gate Smoke Test.

Proves on every push/PR that:
  1. `install.py` installs dotnet-ai-sdlc cleanly into a fresh .NET solution.
  2. Root `Directory.Build.props` compiles real C# code with `TreatWarningsAsErrors=true`
     and active SOLID/IDisposable analyzers (CA1001, CA1501, CA1502, CA1506) + lockfiles.
  3. `static-analysis.sh` collects real XPlat Coverlet Cobertura coverage and passes `check-coverage.py`
     (>=90% line coverage AND >=80% branch coverage).
  4. `run-license-check.py` audits transitive NuGet packages from `packages.lock.json`/`project.assets.json`.
  5. `collate-report.py --fail-on-gate` evaluates to `Release Gate: PASSED` with non-zero .NET tests.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"[FAILED] Command failed ({proc.returncode}): {' '.join(cmd)}", file=sys.stderr)
        if proc.stdout:
            print(proc.stdout[-2500:], file=sys.stderr)
        if proc.stderr:
            print(proc.stderr[-2500:], file=sys.stderr)
        raise SystemExit(proc.returncode)
    return proc


def run_smoke_test(kit_root: Path) -> int:
    kit_root = kit_root.resolve()
    dotnet_bin = shutil.which("dotnet")
    if not dotnet_bin:
        print("[SKIP] dotnet SDK not installed on PATH — cannot run .NET smoke test.", file=sys.stderr)
        return 0

    with tempfile.TemporaryDirectory(prefix="dotnet-ai-sdlc-smoke-") as tmp:
        work = Path(tmp) / "SmokeApp"
        work.mkdir(parents=True)
        gemini_dir = Path(tmp) / "gemini-cfg"
        gemini_dir.mkdir(parents=True)

        print(f"[SMOKE] Scaffolding ephemeral .NET solution in {work} ...")
        _run([dotnet_bin, "new", "sln", "-n", "SmokeApp"], cwd=work)
        sln_file = "SmokeApp.slnx" if (work / "SmokeApp.slnx").is_file() else "SmokeApp.sln"
        _run([dotnet_bin, "new", "classlib", "-n", "SmokeApp.Domain", "-o", "src/SmokeApp.Domain"], cwd=work)
        _run([dotnet_bin, "new", "xunit", "-n", "SmokeApp.UnitTests", "-o", "tests/SmokeApp.UnitTests"], cwd=work)
        _run([dotnet_bin, "new", "xunit", "-n", "SmokeApp.Architecture.Tests", "-o", "tests/SmokeApp.Architecture.Tests"], cwd=work)

        _run([dotnet_bin, "sln", sln_file, "add", "src/SmokeApp.Domain/SmokeApp.Domain.csproj"], cwd=work)
        _run([dotnet_bin, "sln", sln_file, "add", "tests/SmokeApp.UnitTests/SmokeApp.UnitTests.csproj"], cwd=work)
        _run([dotnet_bin, "sln", sln_file, "add", "tests/SmokeApp.Architecture.Tests/SmokeApp.Architecture.Tests.csproj"], cwd=work)
        _run([dotnet_bin, "add", "tests/SmokeApp.UnitTests/SmokeApp.UnitTests.csproj", "reference", "src/SmokeApp.Domain/SmokeApp.Domain.csproj"], cwd=work)
        _run([dotnet_bin, "add", "tests/SmokeApp.Architecture.Tests/SmokeApp.Architecture.Tests.csproj", "reference", "src/SmokeApp.Domain/SmokeApp.Domain.csproj"], cwd=work)

        # Clean default Class1/UnitTest1 and write clean OOP domain + unit + architecture tests
        (work / "src" / "SmokeApp.Domain" / "Class1.cs").unlink(missing_ok=True)
        (work / "tests" / "SmokeApp.UnitTests" / "UnitTest1.cs").unlink(missing_ok=True)
        (work / "tests" / "SmokeApp.Architecture.Tests" / "UnitTest1.cs").unlink(missing_ok=True)

        (work / "src" / "SmokeApp.Domain" / "PricingPolicy.cs").write_text(
            """using System;

namespace SmokeApp.Domain;

public sealed class PricingPolicy
{
    public decimal CalculateTotal(decimal subtotal, decimal discountPercent)
    {
        if (subtotal < 0m)
        {
            throw new ArgumentOutOfRangeException(nameof(subtotal), "Subtotal must be non-negative.");
        }

        if (discountPercent < 0m || discountPercent > 50m)
        {
            throw new ArgumentOutOfRangeException(nameof(discountPercent), "Discount must be between 0 and 50.");
        }

        return Math.Round(subtotal * (1m - (discountPercent / 100m)), 2, MidpointRounding.AwayFromZero);
    }
}
""",
            encoding="utf-8",
        )

        (work / "tests" / "SmokeApp.UnitTests" / "PricingPolicyTests.cs").write_text(
            """using System;
using SmokeApp.Domain;
using Xunit;

namespace SmokeApp.UnitTests;

public sealed class PricingPolicyTests
{
    private readonly PricingPolicy _policy = new();

    [Fact]
    public void CalculateTotal_AppliesDiscountCorrectly()
    {
        var total = _policy.CalculateTotal(100m, 15m);
        Assert.Equal(85.00m, total);
    }

    [Fact]
    public void CalculateTotal_ThrowsOnNegativeSubtotal()
    {
        Assert.Throws<ArgumentOutOfRangeException>(() => _policy.CalculateTotal(-1m, 0m));
    }

    [Theory]
    [InlineData(-5)]
    [InlineData(55)]
    public void CalculateTotal_ThrowsOnInvalidDiscount(decimal discount)
    {
        Assert.Throws<ArgumentOutOfRangeException>(() => _policy.CalculateTotal(100m, discount));
    }
}
""",
            encoding="utf-8",
        )

        (work / "tests" / "SmokeApp.Architecture.Tests" / "DomainArchitectureTests.cs").write_text(
            """using System;
using System.Linq;
using SmokeApp.Domain;
using Xunit;

namespace SmokeApp.Architecture.Tests;

public sealed class DomainArchitectureTests
{
    [Fact]
    public void DomainAssembly_MustNotDependOnEfCoreOrAspNetCore()
    {
        var domainAssembly = typeof(PricingPolicy).Assembly;
        var referenced = domainAssembly.GetReferencedAssemblies();
        Assert.NotEmpty(referenced);

        var hasForbidden = referenced.Any(a =>
            a.Name != null && (
                a.Name.Contains("EntityFramework", StringComparison.OrdinalIgnoreCase) ||
                a.Name.Contains("AspNetCore", StringComparison.OrdinalIgnoreCase)));

        Assert.False(hasForbidden, "Domain layer must remain decoupled from EF Core and ASP.NET Core.");
    }
}
""",
            encoding="utf-8",
        )

        # Install the dotnet-ai-sdlc kit into the ephemeral solution
        print("[SMOKE] Running install.py into ephemeral solution...")
        _run(
            [
                sys.executable,
                str(kit_root / "install.py"),
                "--target",
                str(work),
                "--gemini-config-dir",
                str(gemini_dir),
            ],
            cwd=kit_root,
        )

        # Verify Directory.Build.props + lockfiles + static-analysis + coverage + license + report collator
        report_dir = work / "deployments" / "reports" / "smoke"
        env = dict(os.environ)
        env["PYTHON_BIN"] = sys.executable

        print("[SMOKE] Running Stage 1 static-analysis.sh (Release build, 0 warnings, xUnit, Cobertura >=90%)...")
        _run(["bash", str(work / "deployments" / "static-analysis" / "static-analysis.sh"), str(report_dir)], cwd=work, env=env)

        cov_path = report_dir / "coverage-summary.json"
        cov = json.loads(cov_path.read_text(encoding="utf-8"))
        if not cov.get("passed"):
            raise SystemExit(f"[FAILED] Smoke coverage gate failed: {cov}")
        print(
            f"[SMOKE] Coverage passed: line={cov.get('overall_line_coverage_pct')}%, "
            f"branch={cov.get('overall_branch_coverage_pct')}%"
        )

        print("[SMOKE] Running transitive NuGet license audit + SCA...")
        _run([sys.executable, str(work / "deployments" / "security-checks" / "run-license-check.py"), "--repo-root", str(work), "--output-dir", str(report_dir)], cwd=work, env=env)
        lic = json.loads((report_dir / "license-report.json").read_text(encoding="utf-8"))
        if lic.get("total_packages_audited", 0) <= 0:
            raise SystemExit(f"[FAILED] Expected transitive NuGet packages to be audited, got: {lic}")

        print("[SMOKE] Running collate-report.py --fail-on-gate...")
        _run(
            [
                sys.executable,
                str(work / "deployments" / "reports" / "collate-report.py"),
                "--repo-root",
                str(work),
                "--report-dir",
                str(report_dir),
                "--fail-on-gate",
            ],
            cwd=work,
            env=env,
        )

        html_report = (report_dir / "release-report.html").read_text(encoding="utf-8")
        if "Release Gate: PASSED" not in html_report:
            raise SystemExit("[FAILED] Smoke HTML report did not report Release Gate: PASSED.")

        print("[PASS] Ephemeral .NET 8 Template & CI Gate Smoke Test succeeded!")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ephemeral .NET 8 template & CI gate smoke test.")
    parser.add_argument("--kit-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    return run_smoke_test(args.kit_root)


if __name__ == "__main__":
    sys.exit(main())
