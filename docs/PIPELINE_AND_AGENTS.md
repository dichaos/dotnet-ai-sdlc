# Pipeline, Agent Roster & AI Token Engineering (How It Works & Why)

This guide explains **how the Lights-On Coding Factory is built** and **why each architectural & AI engineering decision exists**.

---

## 1. Risk-Tiered Human Gates (Why Not One-Size-Fits-All?)

Forcing an ADR and full Reqnroll `.feature` file for a 1-line doc typo causes **gate fatigue**—leading engineers to rubber-stamp reviews. Instead, `.agents/rules/mandatory-ai-sdlc.md` uses **Risk-Tiered Change Tracks**:

| Track | Scope | Gate 0 (ADR) | Gate 1 (Test Lock) | Dev Triad & CI | Gate 2 (Diff Sign-Off) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Track S** | Docs, comments, typo/cosmetic tweaks | Skip | Skip | Existing lint + tests (`0` warnings) | **Mandatory** |
| **Track M** | Localized bug fixes, small internal refactors | Optional | **Mandatory** regression test lock | Dev Triad (AST, `0` warnings, coverage, SAST/SCA) | **Mandatory** |
| **Track L** *(Default)* | Features, APIs, schema, auth, infra/CI | **Mandatory** ADR | **Mandatory** 4-tier Pyramid (`Unit >= Integration >= BDD`) + SHA-256 locks | Full Dev Triad (`--require-locks`) + full OSS suite | **Mandatory** + HTML report |

### Living Memory (`#ai-pin` & `#ai-ignore`)
During Gate 2 or PR reviews, writing `#ai-pin: <rule>` or `#ai-ignore: <signature>` persists a permanent Markdown decision via `codebase-rag` (`record_living_memory_decision`) into `docs/decisions/`, automatically retrieved and enforced on every future run.

---

## 2. Agent Roster & Execution Modes

| Agent / Role | Execution Engine | Permissions | Purpose |
| :--- | :--- | :--- | :--- |
| **`QA-spec-agent.md`** | LLM (`flash` or Lean Mode) | Read-only + draft `.feature`/plan | Proposes all 4 pyramid tiers (`unit`, `integration`, `architecture`, uncapped `bdd`) for Gate 1 |
| **`triad-enricher-agent.md`** | LLM (`flash` Cycle 1 / `pro` Cycle 2+) | Read-only + `codebase-rag` | Calls `get_feature_context_bundle` once; emits scope-bounded JSON plan (`allowed_files`, `do_not_touch`) |
| **`triad-fixer-agent.md`** | LLM (`inherit` / `pro`) | Write code & tests (AST-hook guarded) | Implements production + test code strictly inside `allowed_files`; physically blocked by `pre_write_ast_gate.py` |
| **`triad-evaluator-agent.md`** | **0-Token Direct CLI** | Command-only | Runs `triad_evaluator.py --require-locks` (SHA-256 locks, active non-skipped counts, `Unit >= BDD`, AST, 0-warning build, tests) |
| **`sec-sast-sca-agent.md`** | **0-Token Direct CLI** | Command-only | Runs `run_local_devsecops.py --skip-dast` (Semgrep OWASP+SOLID, DevSkim, Gitleaks, OSV, Syft/Grype, Transitive License, `diff-cover`) |
| **`sec-dast-agent.md`** | On-demand CLI + LLM triage | DAST CLI | Runs authenticated OWASP ZAP OpenAPI + optional Nuclei against live API and routes findings to Dev Triad |
| **`sre-anomaly-detector-agent.md`** | Scheduled / `sre-healer` | Telemetry read | Audits Prometheus Golden Signals & Grafana Alerts over gapless `[lastExecutionTimeUtc -> NOW]` window |
| **`sre-error-log-agent.md`** | Scheduled / `sre-healer` | Loki read | Scans Grafana Loki error/critical streams, filters `#ai-ignore`, opens repro tickets on `sre/<slug>` branches |
| **`sre-slow-query-agent.md`** | Scheduled / `sre-healer` | Postgres read | Detects `pg_stat_statements` queries > `250ms` and proposes non-transactional `CREATE INDEX CONCURRENTLY` fixes |

### Trigger Cadence
- **Automatic in Feature / Bug Pipeline (`ai-sdlc` / `dev-triad`):** `QA-spec-agent`, `triad-enricher-agent`, `triad-fixer-agent`, plus 0-token CLI `triad_evaluator.py` & `run_local_devsecops.py`.
- **Manual / On-Demand:** `setup-deployment-env` (once per repo or new cloud target), `sec-dast-agent` (live API DAST), `deploy-via-ci-gate`, `run_clean_room_validation.py`.
- **Scheduled Automations (`install.py --install-sre-automation`) or Manual (`sre-healer`):** 3 project-scoped sidecars in `~/.gemini/config/automations/sre-*-<project>.json`. Fixes are staged on `sre/<slug>` branches—never pushed directly to `main`.

### Hard Script Enforcement vs. Agent-Managed Convention
`dotnet-ai-sdlc` intentionally **reuses your coding agent's existing harness** (Antigravity, Claude Code, Codex, Cursor) rather than introducing a separate LLM agent runtime. Senior engineers evaluating the kit should know exactly which guarantees are enforced deterministically by code versus managed by the host agent's workflow instructions:

| Control | Enforcement Type | Mechanism |
| :--- | :--- | :--- |
| **SA1402, Layer Boundaries, Concrete `DbContext`, Read-Only Queries, Test Smells, `TimeProvider`** | **Hard (Script / Hook)** | `pre_write_ast_gate.py` (`PreToolUse` fail-closed) + `triad_evaluator.py` |
| **Shell Exfiltration, `--no-verify` Bypass, Protected Harness Shell Edits** | **Hard (Script / Hook)** | `pre_command_guard.py` (`PreToolUse` on `run_command`/`Bash`) |
| **Gate-1 `.feature` & 4-Tier Pyramid Immutability (`Unit >= BDD`, No Skips)** | **Hard (Script)** | `triad_evaluator.py --require-locks` (SHA-256 locks + active test counting + `--repeat-new-tests`) |
| **Protected Harness Integrity (`Directory.Build.props`, `.editorconfig`, `deployments/`)** | **Hard (Script)** | `triad_evaluator.py --check-harness-integrity` & `run_clean_room_validation.py` |
| **Zero Compiler Warnings, Line/Branch Coverage, OpenAPI Diff, IaC/SAST/SCA/SBOM/Licenses** | **Hard (Compiler / CI)** | `TreatWarningsAsErrors=true`, `check-coverage.py`, `run-openapi-diff.py`, `run_local_devsecops.py`, `deployments/ci_gate.py` |
| **Max-5-Cycles Cap, Duplicate-Failure Thrashing Guard & `allowed_files` Scope** | **Hard (Opt-In CLI) / Soft (Default)** | Hard-enforced via `triad_evaluator.py --ticket-id <slug> --scope-plan <plan.json>` (halts early on 2 identical failure signatures) |
| **Pausing at Human Gates 0, 1, 2 & Selecting Track S / M / L** | **Soft locally / Hard in Cloud CI** | Agent-managed in interactive desktop chat; hard-enforced via GitHub/GitLab PR labels & branch protection in CI |

### Why There Is No Custom Dev Orchestrator
- **SRE runs cleanly in parallel** because Prometheus, Loki, and PostgreSQL triage are strictly read-only and conflict-free.
- **Development deliberately avoids a bespoke multi-agent orchestrator.** Introducing a custom coordinator only earns its complexity when consolidating independent plans or merging/testing concurrent edits from multiple coding agents. For solo builders and small teams, **Lean Mode** (primary agent harness + 0-token deterministic CLI gates) delivers higher reliability at lower token cost. When parallel tickets are truly independent (e.g., separate vertical slices), use native `git worktree` sandboxes or parallel CI PR jobs rather than custom orchestration code.

---

## 3. AI Engineering: How We Optimize Output Quality & Token Spend

Built to stay fast and affordable on both a **\$200/year Antigravity subscription** and **cloud per-token API runners**:

1. **Zero Rule Duplication (`~65%` Less Always-On Overhead):** `GEMINI.md` is the compact single source of truth; `AGENTS.md` is a 6-line cross-tool pointer; `.agents/rules/mandatory-ai-sdlc.md` holds only the Risk-Tier table.
2. **Two-Stage Progressive RAG + Shared Ticket Context Bundle (`~80%` Fewer RAG Tokens):**
   - `hybrid_rag_mcp.py` caches parsed AST/Markdown chunks incrementally on disk (`.agents/.cache/rag-chunks.json`), skips already-loaded `GEMINI.md`/`AGENTS.md`, and drops irrelevant hits via `min_score`.
   - `search_hybrid_rag` defaults to `mode="summary"` (compact 280-char snippets within `max_chars=3200`) with `get_chunk(chunk_id)` for on-demand hydration.
   - `get_feature_context_bundle(ticket_summary, pattern_types)` replaces 6–10 sequential tool calls with **1 token-budgeted round-trip**.
   - **Shared Ticket Context Snapshot (for Multi-Agent / Parallel Work):** Call `materialize_ticket_context_bundle` (MCP) or `python3 ai-automations/mcp/hybrid_rag_mcp.py --write-ticket-bundle <ticket-id> --summary "<summary>"` once at Stage 0 / Gate 0 to freeze `.agents/.cache/tickets/<slug>/context-bundle.{json,md}`. QA, Enricher, Fixer, and parallel workers all share that exact snapshot while retaining on-demand MCP search for edge cases.
   - **Optional External Integrations:** Ticketing systems (Jira, Linear, GitHub Issues) and notifications (email, Slack) remain strictly optional adapters outside the core kit so zero external accounts or API tokens are required to run locally.
3. **Error-First Diagnostic Compression (`<=400` Tokens) & Thrashing Detection:** `triad_evaluator.py` (backed by `triad_guards.py`) parses MSBuild compiler errors (`file(line,col): error CSxxxx`), failed xUnit/Reqnroll assertions, and AST violations into `compact_diagnostics`, and hashes consecutive failures so 2 identical cycles trigger `thrashing_detected: true` and halt wasted token burn immediately.
4. **Symbol Call-Graph Blast Radius & Living Memory Hygiene:** `rag_graph.py` indexes local C#/TS call & reference edges so `get_symbol_blast_radius` (and auto 1-hop `blast_radius` inside `get_feature_context_bundle`) shows callers/callees before refactoring; `check_living_memory_hygiene.py` audits `docs/decisions/` for stale or conflicting `#ai-pin` rules, and `test_rag_retrieval_eval.py` enforces `recall@5 >= 0.90` on golden queries.
5. **0-Token Deterministic Gates + Complexity Routing:** Evaluators and security scanners execute directly via shell (`0` LLM tokens); `flash` handles spec/grounding; `pro` handles complex domain synthesis and Cycle 2+ root-cause fixes; static instructions stay at the top of prompts for high prompt-cache hit rates.
6. **Local Agent Eval Telemetry:** Every `triad_evaluator.py` run and `pre_write_ast_gate.py` / `pre_command_guard.py` denial appends a lightweight JSONL record to `.agents/.metrics/`. Inspect your factory's health anytime:
   ```bash
   python3 ai-automations/scripts/agent_metrics_summary.py --repo-root .
   ```

---

## 4. Antigravity Prompt Cookbook

- **Full feature / bug lifecycle:** `Use MyFeature.md through my AI-SDLC`
- **Bounded Dev Triad (lean default):** `Run dev-triad on docs/backlog.md item #4`
- **Isolated subagents (opt-in):** `Run dev-triad using isolated subagents on MyFeature.md`
- **Teach permanent rules:** `#ai-pin: Always use decimal (never double) for currency math`
- **Security & Live DAST:** `Run devsecops-gate on my current branch` / `Run Stage 4 DAST using sec-dast-agent`
- **SRE sweep:** `Run sre-healer to audit Grafana, Loki, Prometheus, and slow SQL queries`
- **Configure project / cloud targets:** Paste [`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`](./prompts/SETUP_DEPLOYMENT_PROMPT.md)
- **Deploy through CI gate:** `Deploy using deploy-via-ci-gate to staging`
