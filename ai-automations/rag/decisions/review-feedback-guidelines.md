# PR Review Feedback & Living Memory Conventions

- **Action**: `enforce`
- **Tags**: `#ai-pin`, `#ai-ignore`

## Workflow
When a human engineer comments with `#ai-pin:` or `#ai-ignore:` during review or Human Gate 2:
1. Persist the decision via `codebase-rag` MCP (`record_living_memory_decision`) immediately.
2. Update `ai-automations/rules/custom-architecture.yml` or `devsecops.config.json` if static enforcement applies.
3. When deprecating an older rule, mark it `Status: Superseded` rather than leaving conflicting guidance active.
