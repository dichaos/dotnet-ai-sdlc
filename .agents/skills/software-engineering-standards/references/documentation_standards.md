# Mandatory Code Documentation Standards

## 1. Structural Member Documentation (Docstrings)
Every public C# class, interface, method, property, and TypeScript exported symbol must carry clear XML Docs / TSDoc describing:
- **Summary**: What the type/member guarantees.
- **Parameters & Return Values**: Constraints, units, sentinel values.
- **Exceptions**: Conditions under which domain or validation exceptions are thrown.
- **Concurrency & Invariants**: Thread-safety, idempotency, transaction scope.

## 2. Inline Intent Documentation ("The Why, Not The What")
- Never write redundant comments that restate syntax (`// increment i`).
- Always explain business rules, regulatory thresholds, rounding rules, non-transactional DDL requirements (`CREATE INDEX CONCURRENTLY`), and architectural tradeoffs.

## 3. Contract Specifications
- Keep REST OpenAPI 3.0 (`ProblemDetails` RFC 7807 error responses), AsyncAPI/event contracts, and ADRs (`docs/adr/`) synchronized with implementation changes.
