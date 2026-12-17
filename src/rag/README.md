# RAG (Retrieval-Augmented Generation) Living Memory Base

This directory acts as persistent organizational memory (`codebase-rag`) for AI automations across your `.NET` repository.

- **`errors/`**: Ignored/benign or custom-remediated log, DAST, and runtime signatures (`RAG-ERR-*`, `RAG-SEC-*`, `RAG-SQL-*`).
- **`decisions/`**: Architectural rules, `#ai-pin` package constraints, Reqnroll conventions, and reviewer feedback distilled from PRs.
- **`index.json`**: Fast-lookup index consumed by `hybrid_rag_mcp.py` (`codebase-rag`) alongside your `docs/` Markdown knowledge base.
- **`sre-agent-state.json`**: Crash-safe checkpoint state moved into `ai-automations/state/sre-agent-state.json` at runtime.
