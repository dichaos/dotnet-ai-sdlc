# Reqnroll Step Regex Anchoring & Integration Test Conventions

- **Action**: `enforce`
- **Scope**: `*.BDD.Tests`, `*.Integration.Tests`

## Rules
1. Anchor Reqnroll step attribute patterns cleanly (`^...$`) and avoid ambiguous regex matches across unrelated Step Definition classes.
2. In `WebApplicationFactory<Program>` integration/BDD hosts, register an explicit test authentication scheme name distinct from production Bearer defaults unless testing real JWT validation.
3. Keep each `[Binding]` step class cohesive and compliant with `SA1402` (1 top-level class per file).
