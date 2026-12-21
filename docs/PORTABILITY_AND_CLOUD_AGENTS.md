# Portability to Other Agentic Tools & Running Agents in the Cloud

`dotnet-ai-sdlc` is designed as a **Lights-On Coding Factory**: autonomous execution guarded by deterministic Python/Roslyn/Semgrep gates, with humans firmly in control of architecture, test specs, and release sign-off.

Because ~90% of the intelligence lives in **open standards** (plain Markdown specs, `AGENTS.md`, stdio MCP, Python CLIs, Docker containers, and `.NET` Roslyn analyzers), porting it to another coding agent—or moving execution from your laptop to the cloud—is straightforward. Below is an honest engineering breakdown of what works out of the box and what thin adapter layer changes.

---

## 1. Porting to Claude Code, OpenAI Codex, Cursor, Windsurf & Gemini CLI

### What Works Out of the Box (~90%)
- **Workspace Contract:** `AGENTS.md` (natively read by OpenAI Codex, Cursor, Windsurf, Antigravity, and Claude Code via pointer) + `GEMINI.md`.
- **Skills & Subagent Prompts:** Standard Markdown under `.agents/skills/` and `.agents/agents/`.
- **Local Hybrid RAG MCP (`codebase-rag`):** Standard stdio MCP server (`ai-automations/mcp/hybrid_rag_mcp.py`)—plugs straight into Claude Code (`claude mcp add`), Cursor (`mcp.json`), Windsurf, or Gemini CLI.
- **Deterministic Gates:** Every gate (`triad_evaluator.py`, `run_local_devsecops.py`, `ci-gate.sh`, `collate-report.py`, `fetch_telemetry.py`) is plain Python/Bash/Docker with zero IDE lock-in.
- **Pre-Write Tree-Sitter AST Hook:** `ai-automations/hooks/pre_write_ast_gate.py` natively parses **both** Antigravity (`toolCall.name`/`args`) **and** Claude Code (`tool_name`/`tool_input`) `PreToolUse` JSON schemas!

### Thin Adapter Layer Per Tool (~10%, ~5 Minutes)

| Agentic Tool | Entry Rule File | MCP Registration | Pre-Write AST Hook |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** *(Native)* | `GEMINI.md` + `.agents/rules/` | Automatic via `install.py` | `.agents/hooks.json` *(built-in)* |
| **Claude Code** | Create 2-line `CLAUDE.md` pointing to `AGENTS.md` | `claude mcp add codebase-rag -- .venv/bin/python ai-automations/mcp/hybrid_rag_mcp.py` | Add `.claude/settings.json` `PreToolUse` matcher `Write\|Edit\|MultiEdit` calling `pre_write_ast_gate.py` *(already schema-compatible!)* |
| **OpenAI Codex CLI / Cloud** | Native `AGENTS.md` | Register `codebase-rag` in `~/.codex/config.toml` | Runs post-write via `triad_evaluator.py --require-locks` |
| **Cursor / Windsurf** | Native `AGENTS.md` (or symlink `.cursor/rules/`) | Add `codebase-rag` to `.cursor/mcp.json` | Runs post-write via `triad_evaluator.py --require-locks` |
| **Gemini CLI** | Native `GEMINI.md` | Register `codebase-rag` in `~/.gemini/settings.json` | Runs post-write via `triad_evaluator.py --require-locks` |

Example `.claude/settings.json` hook for **Claude Code**:
```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          { "type": "command", "command": ".venv/bin/python ai-automations/hooks/pre_write_ast_gate.py" }
        ]
      }
    ]
  }
}
```

---

## 2. Running Agents in the Cloud (Instead of Locally)

### Why Cloud Execution Is Straightforward
Every deterministic verifier in this repo (`ci-gate.sh`, `triad_evaluator.py`, `run_local_devsecops.py`, `hybrid_rag_mcp.py`, `fetch_telemetry.py`) is **100% headless CLI + Docker**. You can run the exact same pipeline inside **GitHub Actions**, **GitLab CI**, **Google Cloud Run Jobs**, **AWS CodeBuild / ECS Tasks**, **Azure Container Apps Jobs**, or a **Kubernetes CronJob / ephemeral dev container**.

### 3 Honest Engineering Shifts When Moving From Laptop to Cloud
Before running agents in the cloud, plan for these three real architectural differences:

1. **Interactive IDE Gates Become Async PR / Issue Approval Gates:**
   - Locally, the agent pauses in your chat pane for **Gate 0** (ADR), **Gate 1** (4-tier Test Pyramid + `.feature`), and **Gate 2** (diff sign-off).
   - In the cloud, map each gate to a GitHub/GitLab workflow trigger:
     - **Gate 0:** Agent opens a Draft PR with `docs/adr/XXXX.md` -> human comments `/approve-gate0` (or applies label `gate0-approved`).
     - **Gate 1:** Agent commits `.feature` + Gate-1 plan JSON -> human reviews PR and applies `gate1-approved` -> CI locks SHA-256 hashes and triggers the bounded Dev Triad job.
     - **Gate 2:** Dev Triad pushes verified commits + posts `release-summary.md` as a PR comment -> human reviews and merges.
2. **Billing Shifts from Flat Subscription (\$200/yr) to Per-Token API Billing:**
   - Desktop IDE usage rides on your flat Antigravity subscription. Headless cloud runners (GitHub Actions / Cloud Run Jobs / K8s) normally authenticate via API keys (Gemini API, Anthropic API, OpenAI API).
   - That is why this kit includes **Principal AI Engineer token optimizations** out of the box: deduplicated rules (`~65%` less static overhead), two-stage progressive RAG + 1-call `get_feature_context_bundle` (`~80%` less RAG bloat), error-first `compact_diagnostics` (`<=400` tokens on retries), Risk-Tiered Track S/M/L gates, and **0-token CLI execution** for evaluators and security scanners.
3. **Cloud Security, Sandboxing & Observability Networking:**
   - Run headless coding agents inside ephemeral containers with **branch-only write tokens** (never direct push to `main`) and explicit `permissions` scoping.
   - Configure cloud SRE agents with HTTPS observability URLs (`prometheus_url`, `loki_url`, `grafana_url`, `tempo_url`) over private VPC/VPN + `GRAFANA_API_TOKEN` instead of `localhost`.

---

## 3. Per-Ticket Sandboxes & Clean-Room Validation

When a coding agent and its validator share the same writable workspace, stale build artifacts (`bin/`/`obj/`), environment drift, or accidental edits to guardrail configs (`.editorconfig`, `Directory.Build.props`, `deployments/`) can produce false greens.

### 1. Per-Ticket Sandboxes
- **Local development:** Give each ticket its own isolated branch and directory via `git worktree add ../wt-<ticket> -b feat/<ticket>` so concurrent or back-to-back tickets never bleed untracked state into each other.
- **Cloud / CI:** Run each ticket end-to-end inside a fresh ephemeral container (GitHub Actions runner, Cloud Run Job, ECS Task, or Kubernetes Job) mounted with only that ticket's branch.

### 2. Clean-Room Validator (`run_clean_room_validation.py`)
Where implementation and validation are separated, validate candidate changes inside a **clean room** initialized exclusively from the trusted base branch (so analyzer rules, CI scripts, and hooks come from the base commit—not from the agent's writable tree):

```bash
# Local clean-room validation (exports ONLY the candidate patch into a fresh base checkout):
python3 ai-automations/scripts/run_clean_room_validation.py \
  --repo-root . \
  --base-ref main \
  --validate-cmd "bash deployments/ci-gate.sh --skip-deploy"

# Full OS/SDK container clean-room validation (optional Docker isolation):
python3 ai-automations/scripts/run_clean_room_validation.py \
  --repo-root . \
  --base-ref main \
  --docker-image mcr.microsoft.com/dotnet/sdk:8.0 \
  --validate-cmd "bash deployments/ci-gate.sh --skip-deploy"
```

By default, `run_clean_room_validation.py` **rejects any candidate patch that modifies protected harness paths** (`Directory.Build.props`, `.editorconfig`, `.semgrepignore`, `.agents/hooks.json`, `ai-automations/hooks/`, `ai-automations/orchestration/triad_evaluator.py`, `deployments/`) unless `--allow-harness-edits` is explicitly approved by a human.
