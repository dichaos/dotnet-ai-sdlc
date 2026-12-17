# Real-Time & Event-Driven Architecture Reference Guide

This reference defines architectural patterns for real-time updates and asynchronous event-driven messaging across `.NET` services.

---

## 1. Push Over Poll
- Prohibit periodic HTTP polling loops whenever **Server-Sent Events (SSE)**, **WebSockets**, **SignalR**, or **gRPC streaming** can push state transitions immediately.
- Include heartbeats, reconnection with exponential backoff + jitter, and sequence/timestamp resynchronization on reconnect.

## 2. Asynchronous Messaging & Outbox
- Decouple high-throughput ingress and background workflows via message brokers (RabbitMQ, Kafka, Azure Service Bus).
- Use the **Transactional Outbox Pattern** so DB mutations and published integration events never suffer dual-write inconsistencies.
- Enforce **Idempotent Consumers** keyed on `EventId` / `CorrelationId` and route poison messages to Dead-Letter Queues (DLQ) with structured Loki error logging.
