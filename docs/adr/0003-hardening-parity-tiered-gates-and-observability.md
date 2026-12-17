# ADR-0003: Pipeline Hardening, Local-CI Security Parity, Risk-Tiered Autonomy & Distributed Tracing

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** Engineering Architecture Review (QA, DevOps, SecOps, Architect, Software Eng)

## Context
An end-to-end engineering audit of `dotnet-ai-sdlc` identified ten high-leverage reliability, security, and ergonomics gaps:
1. Pre-write AST hook path drift (`../ai-automations/...`), bypass on multi-edit `edit_file` (`Edits[]`), fail-open missing Tree-Sitter behavior, `layer_boundaries` dict/list schema mismatch, and `IReadDbContext` regex false positives.
2. Fail-open security scanners (`run-oss-security-tools.py`, `run-sca-scan.py`), floating `:latest` Docker images, `.semgrepignore` hiding `collate-report.py`, and GitHub Actions silently skipping OSS security scanners.
3. Local-vs-CI SAST rule mismatch where local `opengrep` dropped OWASP Top 10 and Security Audit rulesets.
4. Deployment safety gaps (`rsync --delete` not excluding `.env*`, unescaped SSH variables, local healthcheck timeout exiting `0`, no immutable rollback), Loki missing compactor retention, Prometheus missing volume/retention, and unauthenticated `0.0.0.0` observability bindings.
5. No live `.NET` template smoke test in GitHub Actions, missing `unittest-results.json` output, zero-test vacuous Release Gate passes, missing branch coverage enforcement, and anti-gaming loopholes in `triad_evaluator.py`.
6. `Directory.Build.props` suppressing `CA1001`/`CA1501`/`CA1502`/`CA1506` and leaving `RestorePackagesWithLockFile` disabled; license checker missing transitive NuGet/npm/SBOM graphs.
7. Gate fatigue from applying heavy ADR + BDD ceremony to trivial doc/typo changes; global `codebase-rag` MCP key collision across multiple projects; no safe `--upgrade` path.

## Decision
1. **Fail-Closed Guardrails & Shared Core**: Introduce `ai-automations/orchestration/ai_sdlc_common.py` (BOM-safe JSON, normalized `layer_boundaries`, centralized pinned container tags), fix `.agents/hooks.json` & `pre_write_ast_gate.py` (`Edits[]` + fail-closed), fix `ast_parser.py`, and add `threading.RLock` to `hybrid_rag_mcp.py`.
2. **Full SecOps Parity & Transitive Compliance**: Pin all security Docker images, fail closed on scanner/network errors and in `AI_SDLC_STRICT_CI=true`, prefer full OWASP+SOLID Semgrep parity over partial local scans, scan `deployments/reports/*.py`, audit transitive dependencies from CycloneDX SBOM + `packages.lock.json` + `project.assets.json` + `package-lock.json`, and re-enable `CA1001`/`CA1501`/`CA1502`/`CA1506` + `RestorePackagesWithLockFile` in `Directory.Build.props`.
3. **Production-Safe Deploys & Full 3-Pillar Observability**: Bind local observability to `127.0.0.1`, enable Loki compactor retention, persist Prometheus TSDB with retention caps, add **Grafana Tempo** for OTLP distributed traces cross-linked with Loki `TraceId`, exclude `.env*`/`.venv`/`.agents` from remote `rsync`, use shell-safe `printf '%q'` quoting, fail on local healthcheck timeouts, and support immutable prebuilt image promotion with auto-rollback in `remote-deploy.sh`.
4. **Hardened QA Gates & CI Matrix**: Emit `unittest-results.json` via `run-python-tests.py`, enforce non-zero executed tests & line+branch coverage + non-empty assemblies, harden `triad_evaluator.py` (ignore comments & `Skip=`, enforce `Unit >= BDD`, add `--require-locks`), support `Stryker.NET --since <branch>`, and add ephemeral `.NET 8` template smoke + Windows PowerShell parity CI jobs.
5. **Risk-Tiered Autonomy & Multi-Project Isolation**: Adopt **Track S / Track M / Track L** change tracks in `mandatory-ai-sdlc.md` / `GEMINI.md` / `AGENTS.md`, namespace MCP keys as `codebase-rag-<project-slug>`, and add `.agents/.ai-sdlc-manifest.json` + `install.py --upgrade`.

## Consequences
- Every local and CI security check fails closed with deterministic versions and full rule parity.
- Consuming `.NET` projects gain multi-project isolation, safe kit upgrades, real distributed tracing, and lower day-to-day gate friction without compromising Track L feature rigor.
