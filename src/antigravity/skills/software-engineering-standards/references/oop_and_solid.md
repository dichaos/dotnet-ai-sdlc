# Object-Oriented Programming (OOP) & SOLID Reference Guide

This reference provides strict architectural standards and guidelines for designing and implementing Object-Oriented systems that adhere strictly to OOP and SOLID principles.

---

## 1. Core Object-Oriented Principles

### 1.1 Encapsulation & Information Hiding
- **Protect Invariants**: Internal object state must NEVER be directly exposed or modified from the outside. State mutations must occur through explicit, intent-revealing domain methods (e.g., `account.Debit(amount)` instead of `account.Balance -= amount`).
- **Private by Default**: All class fields/properties must default to `private` or `protected`. Public setters are prohibited on domain entities and value objects.
- **Immutability for Value Objects**: Value objects (e.g., `Money`, `EmailAddress`, `DateRange`) must be completely immutable once instantiated, validating self-consistency in their constructors.
- **Tell, Don't Ask**: Do not query an object's state to make decisions outside that object. Tell the object what operation to perform, allowing it to encapsulate its own business logic.

### 1.2 Abstraction & Ubiquitous Language
- **Model the Problem Domain**: Classes, methods, and variables must reflect real domain concepts and ubiquitous business terminology, not raw database schemas or technical implementations.
- **Separation of Contract and Implementation**: Depend upon abstractions (interfaces or abstract base classes) rather than concrete implementations across architectural boundaries.
- **Shield Consumers from Complexity**: Hide intricate algorithms, synchronization logic, and external protocols behind expressive facades and service interfaces.

### 1.3 Polymorphism over Conditional Branching
- **Eliminate Type-Checking Conditionals**: Prohibit `switch` statements or `if-else` chains that inspect object types, enum statuses, or discriminant flags to decide behavior.
- **Polymorphic Dispatch**: Use polymorphism (Strategy, State, Visitor, or polymorphic domain methods) so adding a new type requires adding a new class rather than modifying existing branching code.

### 1.4 Favor Composition Over Inheritance
- **Strict "Is-A" Criteria**: Use class inheritance solely when there is a true, unbreakable, polymorphic behavioral relationship that satisfies Liskov Substitution.
- **Composition & Delegation**: Use composition with dependency injection and interface delegation rather than deep inheritance hierarchies (`CA1501 <= 4`).

---

## 2. SOLID Principles in Practice

| Principle | Core Rule | Code Smell to Avoid | Correct Design Pattern |
| :--- | :--- | :--- | :--- |
| **S - Single Responsibility** | A class should have only one reason to change. | God classes, mixed business logic with persistence/UI/serialization. | Extract dedicated domain services, repositories, validators, and serializers (`SA1402`). |
| **O - Open/Closed** | Open for extension, closed for modification. | Modifying existing methods when new rules or types are introduced. | Strategy Pattern, Decorator Pattern, Middleware pipelines, Plugin abstractions. |
| **L - Liskov Substitution** | Subtypes must be completely substitutable for their base types. | Throwing `NotImplementedException`, weakening preconditions. | Interface Segregation, composition, contract verification. |
| **I - Interface Segregation** | Clients must not depend upon interfaces they do not use. | Monolithic interfaces (`IService`, `IManager`). | Focused role-specific interfaces (`IOrderQueries`, `IOrderCommands`, `IStreamPublisher`). |
| **D - Dependency Inversion** | High-level and low-level modules depend on abstractions. | `new SqlConnection()`, `new HttpClient()`, concrete `DbContext` in controllers. | Constructor Dependency Injection (IoC). |
