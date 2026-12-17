# Security Architecture, DevSecOps Gates & Hardening

Stage 2 security verification lives in `deployments/security-checks/security-checks.sh` (Linux/macOS) and `deployments/security-checks/security-checks.ps1` (Windows), as well as `ai-automations/orchestration/run_local_devsecops.py`.

---

## 1. Automated Security Pillars (Free & Local)

### 1.1 Software Composition Analysis (SCA)
- **Native Audits (`deployments/security-checks/run-sca-scan.py`)**: Executes `dotnet list <solution> package --vulnerable --include-transitive --format json` and `npm audit --omit=dev --json` (when frontend exists), aggregating CVEs into `dependency-vulnerabilities.json`.
- **Container & Filesystem Scanning**: Optional Trivy (`aquasec/trivy fs`) inside `run_local_devsecops.py`.
- **Blocking Criteria**: Fails when unsuppressed vulnerabilities meet `--fail-on HIGH` (or configured threshold).

### 1.2 Proprietary-Safe Open-Source License Compliance (`run-license-check.py`)
- Audits resolved NuGet packages (`obj/project.assets.json` + `.nuspec`), npm packages (`package-lock.json`), and Python packages.
- **Zero Strong-Copyleft Policy**: Automatically blocks `GPL-*`, `AGPL-*`, `SSPL-*`, `EUPL-*`, and non-compliant/bundled weak copyleft while verifying permissive licenses (`MIT`, `Apache-2.0`, `BSD-*`, `ISC`, `Microsoft .NET Library`).

### 1.3 Semgrep / Opengrep SAST
- Scans C#, TypeScript, and Dockerfiles against `p/csharp`, `p/typescript`, `p/dockerfile`, `p/owasp-top-ten`, `deployments/static-analysis/csharp-solid-rules.yml`, and `ai-automations/rules/custom-architecture.yml`, honoring `.semgrepignore`.

### 1.4 OWASP ZAP Dynamic Application Security Testing (DAST)
- Runs `zaproxy/zap-stable zap-api-scan.py` against your running API OpenAPI/Swagger endpoint using `deployments/security-checks/zap/zap-baseline.conf` (zero-tolerance `FAIL` policy for SQLi, XSS, path traversal, missing security headers, insecure cookies, debug stack trace leakage).

---

## 2. Production Hardening Checklist
1. Disable Swagger/OpenAPI UI in production (`EnableSwagger=false`) or gate behind authenticated internal ingress.
2. Enforce HTTPS (`RequireHttpsMetadata=true`), strict CORS (`WithOrigins(...)` instead of `AllowAnyOrigin`), and defensive headers (`X-Content-Type-Options: nosniff`, `Content-Security-Policy`, `Strict-Transport-Security`).
3. Never commit `.env` secrets, API keys, or dev fallback passwords to Git; inject runtime secrets via environment variables or a secret store.
4. Never ship dev-only bypass auth handlers in `Production` environments.
