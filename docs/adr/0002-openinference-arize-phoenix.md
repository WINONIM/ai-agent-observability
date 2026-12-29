# ADR-0002: OpenInference Telemetry with Self-Hosted Arize Phoenix

- **Status:** Accepted
- **Date:** 2026-12-29

## Context
Standard APM trace viewers render spans as flat HTTP/RPC waterfalls, burying multi-turn prompts, tool call JSON schemas, token counts, and model thinking blocks inside raw string attributes. At the same time, local AI engineers need a self-hosted backend that starts in seconds on a laptop without provisioning multi-container analytics clusters or sending sensitive code transcripts to external SaaS endpoints.

## Decision
We emit OpenTelemetry traces formatted with **OpenInference semantic conventions** (`CHAIN`, `LLM`, and `TOOL` span kinds, structured input/output messages, reasoning attributes, and token usage) over OTLP to a **self-hosted Arize Phoenix** container:
1. Map merged agent turns to `CHAIN` root spans, model generations (including thinking traces and `modelName`) to `LLM` spans, and CLI tool executions to `TOOL` spans.
2. Export spans via standard OTLP HTTP/gRPC configured through `PHOENIX_COLLECTOR_ENDPOINT` and `PHOENIX_PROJECT_NAME` environment variables.
3. Ship a minimal single-container `docker-compose.yml` running Arize Phoenix backed by local SQLite persistence.

## Alternatives Considered & Trade-offs
- **Option A — OpenInference + Self-Hosted Arize Phoenix (Chosen):** Single-container SQLite footprint with purpose-built UI rendering for LLM prompts, thinking blocks, tool calls, and token metrics over standard OTel protocols. We accept adding OpenInference attribute mapping alongside standard OpenTelemetry SDK dependencies.
- **Option B — SigNoz (Rejected):** Requires a heavy ClickHouse + collector multi-container stack that consumes excessive RAM/CPU for local laptop debugging and lacks native thinking-trace UI views.
- **Option C — Jaeger All-in-One (Rejected):** Lightweight single binary, but built for microservice RPC latency rather than LLM observability—inspecting multi-kilobyte prompts and reasoning traces inside raw tag tables is ergonomic friction.
