# ADR-0001: Hybrid Lifecycle Hooks and Transcript Ingestion

- **Status:** Accepted
- **Date:** 2026-12-29

## Context
Tracing local Gemini CLI and agent sessions without modifying agent source code requires reading externally observable artifacts. Neither available signal is complete on its own:
- **Real-time CLI lifecycle hooks** expose exact invocation timestamps, active `modelName`, and workspace environment context, but omit internal model thinking blocks and full token breakdowns.
- **Session transcripts (`transcript_full.jsonl`)** record complete prompt payloads, internal reasoning (`thought`) blocks, and tool inputs/outputs, but lack per-turn `modelName` and workspace metadata.

## Decision
We combine lightweight lifecycle hook listeners with incremental `transcript_full.jsonl` parsing into a unified turn event record:
1. Lifecycle hooks fire at turn and tool boundaries to capture wall-clock start/end timestamps, `modelName`, working directory, and tool exit status.
2. On turn or tool completion, the collector reads new lines from `transcript_full.jsonl` using a saved byte offset to enrich the event with internal thinking traces, messages, and structured tool arguments/results.
3. All transcript and state directory locations are read via environment variables (`.env`), avoiding hardcoded machine paths or writes inside `.gemini/`, `.claude/`, or `.cursor/`.

## Alternatives Considered & Trade-offs
- **Option A — Hybrid Lifecycle Hooks + `transcript_full.jsonl` Merger (Chosen):** Delivers zero-code-change instrumentation with both real-time execution metadata (`modelName`, workspace, precise tool latency) and full reasoning visibility. We accept the complexity of correlating hook invocations with incremental JSONL byte offsets.
- **Option B — Hooks-Only Capture (Rejected):** Simpler event handling, but blind to internal LLM thinking traces and full prompt/completion payloads, defeating root-cause debugging of multi-step agent loops.
- **Option C — Background Transcript Tail Daemon Only (Rejected):** Misses per-turn `modelName` and workspace execution context not written to JSONL lines, and requires keeping a resident background watcher alive at all times.
