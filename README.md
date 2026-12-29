# AI Agent Observability

[![CI](https://github.com/WINONIM/ai-agent-observability/actions/workflows/ci.yml/badge.svg)](https://github.com/WINONIM/ai-agent-observability/actions/workflows/ci.yml)
[![Open PRs](https://img.shields.io/github/issues-pr/WINONIM/ai-agent-observability?style=flat&logo=github)](https://github.com/WINONIM/ai-agent-observability/pulls)
[![Merged PRs](https://img.shields.io/github/issues-search/WINONIM/ai-agent-observability?query=type%3Apr%20is%3Amerged&label=merged%20PRs&style=flat&logo=github&color=success)](https://github.com/WINONIM/ai-agent-observability/pulls?q=is%3Apr+is%3Amerged)
[![License](https://img.shields.io/github/license/WINONIM/ai-agent-observability?style=flat)](LICENSE)

## 1. What does this do?

Captures nested tool calls, internal LLM thinking traces, and per-turn model metadata from local Gemini CLI and agent sessions into a self-hosted Arize Phoenix trace waterfall with zero code changes.

![Arize Phoenix trace waterfall for a local agent session](docs/assets/ai-agent-observability.png)

## 2. How does it work?

```mermaid
flowchart LR
    Hooks["Agent Lifecycle Hooks"] --> CLI["Observability CLI (Typer)"]
    JSONL["transcript_full.jsonl"] --> CLI
    CLI <--> SQLite["SQLite Context & Buffer"]
    CLI -->|"OTLP (OpenInference)"| Phoenix["Arize Phoenix UI (:6006)"]
```

* **Hybrid Signal Merging:** Real-time CLI lifecycle hooks capture exact tool latencies, `modelName`, and workspace context, while incremental `transcript_full.jsonl` reads supply internal model `thought` blocks and full prompt/tool payloads.
* **Cross-Subprocess Trace Trees:** Because each hook runs as an ephemeral subprocess, active `trace_id` and parent `span_id` stacks are persisted per session in local SQLite so child `LLM` and `TOOL` spans nest cleanly under a single `CHAIN` turn trace.
* **Native LLM Rendering:** Merged events are mapped to OpenInference semantic conventions and exported over OTLP to a lightweight, single-container Arize Phoenix instance.

## 3. How do I run it?

```bash
# 1. Configure environment variables (no hardcoded paths or keys)
cp .env.example .env

# 2. Start the local Arize Phoenix UI (http://localhost:6006)
docker compose up -d

# 3. Install dependencies and register local agent lifecycle hooks
uv sync
./scripts/install.sh
```

## 4. Why was it built this way?

* **[ADR-0001: Hybrid Lifecycle Hooks and Transcript Ingestion](docs/adr/0001-hook-and-transcript-ingestion.md)** — Combines real-time hook metadata (`modelName`, workspace, timing) with incremental `transcript_full.jsonl` byte-offset parsing to capture internal thinking traces without modifying agent source code.
* **[ADR-0002: OpenInference Telemetry with Self-Hosted Arize Phoenix](docs/adr/0002-openinference-arize-phoenix.md)** — Adopts OpenInference conventions on a single-container SQLite-backed Phoenix server for native prompt/thinking rendering, avoiding the heavy ClickHouse footprint of SigNoz or flat RPC views in Jaeger.
* **[ADR-0003: Disk-Backed Trace Context Propagation Across Hook Subprocesses](docs/adr/0003-stateless-trace-context-propagation.md)** — Persists `trace_id`, `root_span_id`, and buffered spans in local SQLite across short-lived hook subprocesses, eliminating background daemon race conditions and offline trace loss.
