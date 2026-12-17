# 4-Tier Test Pyramid & Zero-Warnings Policy

- **Action**: `enforce`
- **Scope**: Full `.NET` solution + optional SPA

## Rules
1. Gate-1 plans MUST specify all 4 tiers (`unit`, `integration`, `architecture`, `bdd`), with explicit `na_reason` if a tier is inapplicable.
2. Keep unit tests fastest and widest (`Unit >= Integration >= BDD`), without artificially capping BDD scenario coverage.
3. Build with `TreatWarningsAsErrors=true`, lint frontends with `oxlint --deny-warnings`, and fail Python test runs on `DeprecationWarning`.
