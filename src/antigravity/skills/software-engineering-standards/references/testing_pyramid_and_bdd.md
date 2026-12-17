# Full Testing Pyramid & BDD with Gherkin Reference Guide

This reference defines the required testing strategy across every tier of the testing pyramid, with mandatory BDD Gherkin specifications using **Reqnroll + xUnit** in `.NET`.

---

## 1. The Full Testing Pyramid

```
                / \
               /   \      BDD / Acceptance (Reqnroll + Playwright E2E)
              /  ▲  \     - API workflows, Auth/PBAC, UI journeys (POM)
             /───────\
            /    ▲    \   Architecture Guardrail Tests (*.Architecture.Tests)
           /           \  - Layer boundaries, Controller/DI/CQRS fitness checks
          /─────────────\
         /       ▲       \ Integration & Contract Tests (*IntegrationTests)
        /                 \ - EF Core / Postgres, HTTP WebApplicationFactory, Brokers
       /───────────────────\
      /          ▲          \ Unit Tests (Foundational Base - Widest Tier)
     /                       \ - Domain invariants, Value Objects, Calculators, Mappers
    /─────────────────────────\
```

### 1.1 Tier 1: Unit Tests (Base - Largest Volume)
- **Scope**: Pure domain logic, entity invariants, value object validations, state machines, business algorithms, and isolated services.
- **Speed & Isolation**: Must execute in milliseconds. Inject `TimeProvider` and interface doubles; zero real DB or network calls.

### 1.2 Tier 2: Integration & Contract Tests (Middle Tier)
- **Scope**: EF Core mappings, migrations, query/command handlers, `WebApplicationFactory<Program>` HTTP endpoint contracts, authentication/authorization policies, message brokers, and caches.
- **Naming Convention**: Use clear suffixes recognized by `collate-report.py` and `triad_evaluator.py` (`*IntegrationTests`, `*ControllerTests`, `*EfCoreTests`, `*QueryTests`, `*CommandTests`, `*EndpointsTests`, `*ContractTests`, `src/pages/__tests__/*.test.tsx`).

### 1.3 Tier 3: Architecture Tests
- **Scope**: Reflection/NetArchTest fitness checks verifying controllers depend only on interfaces, domain layers have zero EF/MVC dependencies, and query handlers never inject write contexts.

### 1.4 Tier 4: BDD / Acceptance (Reqnroll + Playwright, Uncapped)
- **Scope**: Declarative `.feature` files capturing business behavior (`Given / When / Then`, `Scenario Outline`) bound cleanly with `using Reqnroll;` (`[Binding]`, `[Scope(Feature = "...")]`, anchored `^...$` regexes with `([^"]*)`).
- **UI Tests**: Use Playwright with the Page Object Model (POM) pattern; never embed raw CSS/XPath selectors inside step definitions.
