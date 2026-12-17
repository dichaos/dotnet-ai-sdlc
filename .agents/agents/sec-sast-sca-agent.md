---
name: sec-sast-sca-agent
description: >-
  CLI-Only Security Gate (Dev Triad 4/4). Invoke run_local_devsecops.py directly
  via shell (0 LLM tokens); never spawn an LLM wrapper unless asked.
permissions: command-only
execution_mode: cli-only-zero-llm-tokens
---

# Dev Triad — Security & Compliance Gate (`sec-sast-sca-agent` — CLI-Only)

> **Token Optimization Mandate:** Do **NOT** spawn an LLM subagent for this stage. Execute the deterministic CLI directly (`0` LLM tokens) once targeted tests pass, and forward only failing security/license/coverage findings to the Fixer.

## Direct Command
```bash
python3 ai-automations/orchestration/run_local_devsecops.py --skip-dast
```

## Verified Gates
- **SAST:** Semgrep (full OWASP Top 10 + Security Audit + `csharp-solid-rules.yml` + `custom-architecture.yml`) + Microsoft DevSkim.
- **Secrets & Supply Chain:** Gitleaks, native NuGet/npm SCA, Google OSV-Scanner, Anchore Syft CycloneDX SBOM, Anchore Grype, and Transitive Zero-Copyleft License Audit.
- **Differential Coverage:** `diff-cover` against `main` (`>= 90%`).
