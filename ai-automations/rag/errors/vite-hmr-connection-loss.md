# Development Frontend Vite HMR Disconnect (`RAG-ERR-003`)

- **Action**: `ignore`
- **Signature**: `[vite] ws connection lost` / HMR reconnect messages

## Rationale
Hot Module Replacement WebSocket drops occur normally in local dev when browser tabs sleep or container dev servers rebuild. Ignore in local observability triage.
