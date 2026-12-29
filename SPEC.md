# Project Specification (`SPEC.md`)

## 1. Problem & Goal
- **What this is:** A lightweight Python observability CLI for tracing local Gemini CLI and agent tool calls in Arize Phoenix.
- **Why it exists (The "Hook"):** Existing telemetry tools require heavy SDK instrumentation; this wraps local agent sessions with zero code changes.
- **Target Audience:** AI engineers debugging multi-step agent loops locally.

## 2. Architecture & Tech Stack
- **Language & Tooling:** Python 3.12, `uv`, `ruff`, `pytest`
- **Core Components:** CLI entrypoint (`typer`), OpenTelemetry exporter, local SQLite buffer, Phoenix UI integration
- **Key Constraints:**
  - Never hardcode API keys, endpoints, or local user paths (use `.env` / environment variables).
  - Do not write application source code inside `.gemini/`, `.claude/`, or `.cursor/` config folders.

## 3. Key Architectural Decisions (To Turn into ADRs)
1. **Decision 1, hooks with transcript_full.jsonl:** Why we combine real-time lifecycle hooks with transcript_full.jsonl parsing (because hooks lack internal thinking traces, while transcripts lack per-turn modelName and workspace context)
2. **Decision 2, openInference with arize phoenix:** Why we chose self-hosted Arize Phoenix with OpenInference conventions over SigNoz or Jaeger (lightweight single-container SQLite footprint + native LLM/thinking UI rendering vs. heavy ClickHouse infrastructure).
3. **Decision 3, stateless trace context propagation:** Why we persist trace_id and root_span_id on disk per conversation turn to reconstruct nested OTel trace trees across short-lived hook subprocesses.

## Implementation Roadmap (1 ADR = 1 Feature Branch & PR)

- [x] **Milestone 1 (`feat/hook-and-transcript-ingestion`):** Implement [ADR-0001](docs/adr/0001-hook-and-transcript-ingestion.md) — Bootstrap Python 3.12 `uv` package & `typer` CLI skeleton, lifecycle hook payload parser, and incremental `transcript_full.jsonl` merger (extracting thinking traces, tool I/O, `modelName`, and workspace context) with `pytest` unit tests over fixture transcripts.
- [ ] **Milestone 2 (`feat/openinference-arize-phoenix`):** Implement [ADR-0002](docs/adr/0002-openinference-arize-phoenix.md) — Build OpenInference span mapper (`CHAIN`, `LLM`, `TOOL` spans with thinking, prompt/completion, and token attributes), `.env`-driven OTLP exporter, single-container `docker-compose.yml` for Arize Phoenix, and unit tests using `InMemorySpanExporter`.
- [ ] **Milestone 3 (`feat/stateless-trace-context-propagation`):** Implement [ADR-0003](docs/adr/0003-stateless-trace-context-propagation.md) — Implement SQLite trace context store and offline span buffer persisting `trace_id`, `root_span_id`, and parent span stacks across ephemeral hook subprocesses, verified with multi-turn nested trace integration tests.
- [ ] **Milestone 4 (`docs/demo-and-quickstart`):** Verify end-to-end quick start (`docker compose up -d` + `./scripts/install.sh`) and capture `docs/assets/ai-agent-observability.png`.
