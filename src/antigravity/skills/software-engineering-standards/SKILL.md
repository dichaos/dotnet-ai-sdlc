---
name: software-engineering-standards
description: >-
  Enforces architectural and coding standards for all software design,
  implementation, refactoring, and code generation. Mandates Object-Oriented
  Programming (OOP) and SOLID principles, comprehensive documentation, the full
  test pyramid with BDD Gherkin tests for UI and API, and real-time/event-driven
  architecture using SSE, WebSockets, gRPC streaming, SignalR, message queues,
  and service buses.
---

# Software Engineering & Code Craftsmanship Standards

This skill governs all code generation, refactoring, architectural design, and test authoring. When tasked with designing or implementing software, you must adhere strictly to the five non-negotiable pillars defined below.

---

## The 5 Non-Negotiable Pillars

```
┌────────────────────────────────────────────────────────────────────────┐
│                   THE 5 ARCHITECTURAL PILLARS                          │
├──────────────────────────┬─────────────────────────────────────────────┤
│ 1. Pure OOP & Modeling   │ Rich domain entities, invariants, value      │
│                          │ objects, polymorphism over conditionals.    │
├──────────────────────────┼─────────────────────────────────────────────┤
│ 2. SOLID Principles      │ SRP, OCP, LSP, ISP, DIP rigorously applied  │
│                          │ to every interface, service, and module.    │
├──────────────────────────┼─────────────────────────────────────────────┤
│ 3. 100% Documentation    │ Full structural docstrings on all members,  │
│                          │ architecture specs, inline domain "why".    │
├──────────────────────────┼─────────────────────────────────────────────┤
│ 4. Full Test Pyramid     │ Unit & Integration tests, plus BDD Gherkin  │
│    + BDD Gherkin         │ feature files and step defs for API & UI.   │
├──────────────────────────┼─────────────────────────────────────────────┤
│ 5. Real-Time First       │ Push over poll: SSE, WebSockets, gRPC       │
│                          │ streams, SignalR, message queues & buses.   │
└──────────────────────────┴─────────────────────────────────────────────┘
```

---

## Detailed References

For comprehensive rules, implementation patterns, and code samples, consult:
- **OOP & SOLID Principles**: [`references/oop_and_solid.md`](./references/oop_and_solid.md)
- **Full Test Pyramid & BDD Gherkin**: [`references/testing_pyramid_and_bdd.md`](./references/testing_pyramid_and_bdd.md)
- **Real-Time & Event-Driven Architecture**: [`references/realtime_and_event_driven.md`](./references/realtime_and_event_driven.md)
- **Mandatory Documentation Standards**: [`references/documentation_standards.md`](./references/documentation_standards.md)

---

## Implementation Procedure for Any Coding Task

### Step 1: Domain Modeling & OOP Design
1. Identify core entities, aggregate roots, value objects, and CQRS read/write DTOs.
2. Encapsulate domain invariants in business services and domain aggregates (with private/protected setters on domain entities).
3. Model business actions with intent-revealing methods (e.g., `order.SubmitPayment(paymentDetails)` instead of mutating status flags directly).
4. Favor polymorphism, strategy patterns, or clean pattern-matching over sprawling procedural conditionals.
5. Favor composition over inheritance (`CA1501 <= 4`); limit class hierarchies to true behavioral subtyping.
6. Respect project-specific architectural rules (`GEMINI.md` and `docs/AI_ARCHITECTURE.md`) and strict 1-type-per-file (`SA1402`) boundaries.

### Step 2: Enforce SOLID Principles
1. **Single Responsibility (SRP)**: Segregate domain models, application orchestration, persistence, messaging, and transport.
2. **Open/Closed (OCP)**: Provide abstraction hooks (strategies, pipelines, interceptors) so new behaviors are added by introducing new classes without modifying existing ones.
3. **Liskov Substitution (LSP)**: Ensure any subclass or interface implementation can be substituted without throwing unexpected exceptions (e.g., `NotImplementedException`).
4. **Interface Segregation (ISP)**: Create small, focused, role-based interfaces (`I*Queries`, `IWriter`, `INotificationHub`). Never generate bloated "god" interfaces.
5. **Dependency Inversion (DIP)**: Depend strictly on interfaces. Inject dependencies via constructor injection. Avoid static singletons or direct instantiations of infrastructure services.

### Step 3: Implement Real-Time & Event-Driven Mechanics
1. **Zero Polling Rule**: Prohibit polling loops, scheduled fetch intervals, or client-side pull timers whenever push/streaming transports apply.
2. **Client-Facing Real-Time**: Use **Server-Sent Events (SSE)**, **WebSockets**, or **SignalR** matching `docs/AI_ARCHITECTURE.md`, with heartbeat monitoring and exponential backoff reconnection.
3. **Service-to-Service Streaming**: Use **gRPC** streaming where appropriate.
4. **Asynchronous Messaging & Service Buses**: Use queues/brokers (RabbitMQ, Kafka, Azure Service Bus) with the **Transactional Outbox Pattern** and **Idempotent Consumers**.

### Step 4: Write Complete Documentation
1. Add structured docstrings (XML Docs, JSDoc/TSDoc, Python Docstrings) to public classes, interfaces, methods, and parameters.
2. Document thrown exceptions, thread-safety, transaction isolation, and idempotency guarantees.
3. Add inline comments explaining non-obvious business logic ("the why", not "the what").

### Step 5: Build the Full Testing Pyramid
Every feature must be covered across all 4 tiers:
1. **Unit Tests (Base Tier)**: Test domain models, value objects, and isolated business logic in milliseconds.
2. **Integration Tests (Middle Tier)**: Test EF Core repositories, DB transactions, HTTP endpoints (`WebApplicationFactory`), messaging brokers, and caches.
3. **Architecture Tests**: Enforce layer/dependency invariants via `*.Architecture.Tests`.
4. **BDD Gherkin Tests (API & UI)**: Write `.feature` files in Gherkin with **Reqnroll + xUnit** (never deprecated `TechTalk.SpecFlow`) and Playwright POM for UI journeys.
