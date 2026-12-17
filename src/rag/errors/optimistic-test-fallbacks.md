# Optimistic Test Fallbacks (`RAG-ERR-001`)

- **Action**: `fix`
- **Signature**: Tests returning success/true when HTTP client or DB dependency fails

## Rule
Never mask missing routes or failed database calls in `.NET` integration or Reqnroll BDD steps with `try { ... } catch { Assert.True(true); }` or silent mock fallbacks. Assert explicit HTTP status codes and database state.
