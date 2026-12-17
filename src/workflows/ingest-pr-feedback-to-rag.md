# Pull Request Feedback to Living Memory (`codebase-rag`) Workflow

## 1. Objective
Extracts `#ai-pin:` and `#ai-ignore:` human reviewer feedback from Pull Requests or Gate-2 reviews into `ai-automations/rag/`.

## 2. Steps
1. Parse review comments containing `#ai-pin:` or `#ai-ignore:`.
2. Call `record_living_memory_decision` (or `record_rag_decision`) on the `codebase-rag` MCP server.
3. Refresh `ai-automations/rules/custom-architecture.yml` or `devsecops.config.json` if static enforcement applies.
4. Mark any contradicted older entry as `Status: Superseded`.
