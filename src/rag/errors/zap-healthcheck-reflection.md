# OWASP ZAP Informational Rules on Dev OpenAPI (`RAG-SEC-001`)

- **Action**: `ignore`
- **Rule IDs**: `10096` (Timestamp Disclosure), `10027` (Suspicious Comments)

## Rationale
ISO timestamps and OpenAPI JSON schema descriptions trigger low/informational noise during local ZAP API scans and are safely suppressed via `deployments/security-checks/zap/zap-baseline.conf`. High and Medium alerts are NEVER suppressed.
