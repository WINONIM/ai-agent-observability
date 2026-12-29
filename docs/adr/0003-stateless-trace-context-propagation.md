# ADR-0003: Disk-Backed Trace Context Propagation Across Hook Subprocesses

- **Status:** Accepted
- **Date:** 2026-12-29

## Context
Agent CLI lifecycle hooks (`BeforeTurn`, `BeforeTool`, `AfterTool`, `AfterTurn`) execute as independent, short-lived OS subprocesses. Because each hook process exits immediately after handling a single event, OpenTelemetry's standard in-memory `Context` cannot survive across events—causing every tool call and LLM generation to appear as an isolated, unlinked root trace unless parent context is persisted externally.

## Decision
We persist active OpenTelemetry trace context (`trace_id`, `root_span_id`, active parent span stack, and transcript read offsets) per conversation session in a local **SQLite state store and span buffer** configured via `AGENT_OBS_SQLITE_PATH`:
1. On turn start, the CLI generates a deterministic 128-bit `trace_id` and 64-bit `root_span_id`, recording them in SQLite keyed by conversation/session ID.
2. Subsequent `BeforeTool` / `AfterTool` subprocesses look up the active turn context in SQLite, reconstruct an OTel `SpanContext` (`is_remote=True`), and attach child `TOOL` and `LLM` spans under the exact parent turn or sub-agent span.
3. Completed spans are buffered in SQLite and flushed to Phoenix on turn completion (or retried cleanly if the local Phoenix container is temporarily offline).

## Alternatives Considered & Trade-offs
- **Option A — Per-Session SQLite Trace Context & Span Buffer (Chosen):** Zero daemon lifecycle management, ACID-safe concurrent writes across rapid subprocess hooks, and resilient offline buffering when Phoenix is not yet running. We accept a small (~1–3 ms) local SQLite read/write per hook invocation.
- **Option B — Long-Running Local Collector Daemon over IPC/HTTP (Rejected):** Keeps OTel context in memory, but introduces daemon startup races, stale PID/socket cleanup bugs, and silent trace loss whenever the background process crashes.
- **Option C — Ad-Hoc JSON Lockfiles in `/tmp` (Rejected):** Vulnerable to race conditions during parallel tool calls or sub-agent invocations and provides no transactional buffer when the OTLP endpoint is unreachable.
