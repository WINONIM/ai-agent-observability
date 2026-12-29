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
3. **Decision 2, stateless trace context propogation:** Why we persist trace_id and root_span_id on disk per conversation turn to reconstruct nested OTel trace trees across short-lived hook subprocesses.

## 4. Milestones / Feature Branches
- [feat/feature-branch-name]: [description of the feature].æ