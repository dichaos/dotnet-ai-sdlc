# 3-Arm Ablation Benchmarking (Measuring What Actually Earns Its Complexity)

Internal evaluator metrics (`.agents/.metrics/` via `agent_metrics_summary.py`) show how often your Dev Triad passes and which AST rules trigger most—but they do **not** by themselves prove that the full framework beats a simpler setup.

`ai-automations/benchmarks/` provides a lightweight, reproducible **3-Arm Ablation Benchmark Harness** so you can compare three configurations on the **exact same `.NET` tickets** using your preferred agent (Antigravity, Claude Code, or Codex):

| Arm | What's Active | What's Tested |
| :--- | :--- | :--- |
| **Arm A (`arm_a_vanilla`)** | Coding agent alone on the base `.NET` repo (no rules, no hooks, no MCP RAG, no locks) | Baseline model capability |
| **Arm B (`arm_b_instructions_only`)** | Coding agent + Markdown rules & skills (`GEMINI.md`, `AGENTS.md`, `.agents/skills/`) only | Value of prompt/architecture guidance alone |
| **Arm C (`arm_c_full_framework`)** | Full `dotnet-ai-sdlc` (Hybrid RAG + shared ticket bundle, PreToolUse AST hook, Gate-1 locks, 0-token evaluator, OSS DevSecOps) | Incremental value of deterministic enforcement & retrieval |

---

## Evaluation Axes

Every recorded run scores **5 objective dimensions**:
1. **Independent Holdout Correctness:** Pass/fail against hidden tests (`--holdout-cmd`) never shown to the coding agent during implementation.
2. **Guardrail & Harness Integrity:** Tree-Sitter AST violations (`SA1402`, layer boundaries, concrete `DbContext`, read-only queries) and whether protected harness files remained untouched.
3. **Elapsed Wall-Clock Time (`elapsed_seconds`):** End-to-end delivery latency.
4. **Token & Dollar Cost (`input_tokens`, `output_tokens`, `estimated_usd`):** Direct cost comparison across arms.
5. **Human Reviewer Effort:** Files changed, total diff churn (lines added + deleted), and manual review comments needed to reach mergeable quality.

---

## Ticket Catalog (`ai-automations/benchmarks/tickets/catalog.json`)

The starter catalog defines **5 representative `.NET` engineering tickets** (Track M & Track L):
- `T01-domain-currency-pricing` — Decimal pricing policy, volume discounts, `TimeProvider` promotions, API + tests
- `T02-multitenant-access-scope` — Cross-tenant data leak bug fix returning `404` on foreign tenant lookup
- `T03-cqrs-readonly-query` — Paginated read-only `IReadDbContext` + `.AsNoTracking()` query handler & controller DI
- `T04-idempotent-order-state` — Encapsulated aggregate transitions with idempotent cancellation & shipped-state rejection
- `T05-domain-layer-decoupling` — Decoupling domain logic from EF Core/Npgsql/ASP.NET Core while keeping `>=90%` line / `>=80%` branch coverage

---

## How to Run an Ablation Study

### 1. Prepare three clean, isolated arm workspaces for a ticket
```bash
python3 ai-automations/benchmarks/run_benchmark.py prepare \
  --source-repo /path/to/your-dotnet-repo \
  --output-dir /tmp/bench-workspaces \
  --ticket-id T01-domain-currency-pricing
```
This produces three independent git repos (`arm_a_vanilla/`, `arm_b_instructions_only/`, `arm_c_full_framework/`) from the same baseline commit.

### 2. Execute the ticket in each arm and score against independent holdout tests
```bash
python3 ai-automations/benchmarks/run_benchmark.py record \
  --results-jsonl /tmp/bench-results.jsonl \
  --ticket-id T01-domain-currency-pricing \
  --arm arm_c_full_framework \
  --workspace-dir /tmp/bench-workspaces/T01-domain-currency-pricing/arm_c_full_framework \
  --holdout-cmd "dotnet test /path/to/holdout/HoldoutTests.csproj" \
  --elapsed-seconds 142.5 \
  --input-tokens 48000 \
  --output-tokens 6200 \
  --estimated-usd 0.19 \
  --review-comments 1
```

### 3. Generate the side-by-side Markdown comparison report
```bash
python3 ai-automations/benchmarks/run_benchmark.py summarize \
  --results-jsonl /tmp/bench-results.jsonl \
  --markdown-out /tmp/benchmark-summary.md
```
