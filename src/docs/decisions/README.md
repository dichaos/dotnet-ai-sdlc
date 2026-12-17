# Living Memory Engineering Decisions (`#ai-pin` / `#ai-ignore`)

Markdown files stored in this folder are automatically indexed by `codebase-rag` (`category="decision-memory"`) with automatic `mtime`-based RAM re-indexing and RRF priority boosting.

- Record new `#ai-pin` or `#ai-ignore` rules via MCP tool `record_living_memory_decision` (or `record_rag_decision` for structured `ai-automations/rag/index.json` rules).
- To retire an obsolete rule, update `- **Status**: Active` to `- **Status**: Superseded` — `codebase-rag` automatically excludes superseded rules on the next query.
