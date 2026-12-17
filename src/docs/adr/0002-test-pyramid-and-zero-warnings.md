# ADR-0002: Full 4-Tier Test Pyramid Enforcement & Zero-Warnings Mandate

- **Status**: Accepted
- **PRD References**: `N05`

## Context
AI coding assistants often over-index on high-level BDD scenarios while skipping unit/integration edge cases, or silence compiler/linter warnings instead of resolving root causes.

## Decision
1. **4-Tier Test Pyramid Locking at Human Gate 1**: `QA-spec-agent` always proposes Unit (widest base), Integration/Contract (middle), Architecture guardrails, and uncapped Reqnroll `.feature` BDD scenarios (apex). Both the `.feature` file AND `.agents/triad-gate1-plan.json` are SHA-256 locked (`triad_evaluator.py --lock-feature` & `--lock-plan`). Missing planned Unit/Integration tiers fail `pyramid_passed` deterministically.
2. **Zero-Warnings Mandate**: `.NET` builds (`TreatWarningsAsErrors=true`), Oxlint (`--deny-warnings`), and Python CI helpers must pass with zero warnings.
