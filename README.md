# AI Agent Observability

[![CI](https://github.com/WINONIM/ai-agent-observability/actions/workflows/ci.yml/badge.svg)](https://github.com/WINONIM/ai-agent-observability/actions/workflows/ci.yml)
[![Open PRs](https://img.shields.io/github/issues-pr/WINONIM/ai-agent-observability?style=flat&logo=github)](https://github.com/WINONIM/ai-agent-observability/pulls)
[![Merged PRs](https://img.shields.io/github/issues-search/WINONIM/ai-agent-observability?query=type%3Apr%20is%3Amerged&label=merged%20PRs&style=flat&logo=github&color=success)](https://github.com/WINONIM/ai-agent-observability/pulls?q=is%3Apr+is%3Amerged)
[![License](https://img.shields.io/github/license/WINONIM/ai-agent-observability?style=flat)](LICENSE)

## 1. What does this do?

Captures nested tool calls, internal LLM thinking traces, and per-turn model metadata from local Gemini CLI and agent sessions into a self-hosted Arize Phoenix trace waterfall with zero code changes.

![Arize Phoenix trace waterfall for a local agent session](docs/assets/ai-agent-observability.png)

### Interactive Walkthrough

https://github.com/user-attachments/assets/68a92e33-720a-4048-a239-d8d90c91f247

## 2. How does it work?

```mermaid
flowchart LR
    Hooks["Agent Lifecycle Hooks"] --> CLI["agent-obs CLI (uv tool)"]
    JSONL["transcript_full.jsonl"] --> CLI
    CLI <--> SQLite["~/.local/state/agent-obs/buffer.db"]
    CLI -->|"OTLP/HTTP (:6006)"| Phoenix["Arize Phoenix UI (Host-Mounted)"]
```

* **Hybrid Signal Merging:** Real-time CLI lifecycle hooks capture exact tool latencies, `modelName`, and workspace context, while incremental `transcript_full.jsonl` reads supply internal model `thinking` blocks and full prompt/tool payloads.
* **Global XDG Isolation:** Installed globally via `uv tool`, `agent-obs` stores user config (`~/.config/agent-obs/.env`), transient SQLite state (`buffer.db`), and host-mounted Phoenix storage (`~/.local/state/agent-obs/phoenix`) outside project workspaces and hidden IDE folders.
* **Cross-Subprocess Trace Trees:** Active `trace_id` and parent `span_id` stacks persist per session in `buffer.db` so child `LLM` and `TOOL` OpenInference spans nest cleanly under a single `CHAIN` turn trace and prune after OTLP export.

## 3. How do I run it?

```bash
# 1. Install the global CLI and inspect resolved XDG paths
uv tool install .
mkdir -p ~/.config/agent-obs && cp .env.example ~/.config/agent-obs/.env
agent-obs --show-paths

# 2. Start self-hosted Arize Phoenix (http://localhost:6006)
docker compose up -d

# 3. Register local agent lifecycle hooks
./scripts/install.sh
```

## 4. Why was it built this way?

* **[ADR-0001: Hybrid Lifecycle Hooks and Transcript Ingestion](docs/adr/0001-hook-and-transcript-ingestion.md)** — Combines real-time hook metadata (`modelName`, workspace, timing) with incremental `transcript_full.jsonl` byte-offset parsing to capture internal thinking traces without modifying agent source code.
* **[ADR-0002: OpenInference Telemetry with Self-Hosted Arize Phoenix](docs/adr/0002-openinference-arize-phoenix.md)** — Adopts OpenInference conventions on a single-container SQLite-backed Phoenix server for native prompt/thinking rendering, avoiding the heavy ClickHouse footprint of SigNoz or flat RPC views in Jaeger.
* **[ADR-0003: Disk-Backed Trace Context Propagation Across Hook Subprocesses](docs/adr/0003-stateless-trace-context-propagation.md)** — Persists `trace_id`, `root_span_id`, and buffered spans in local SQLite across short-lived hook subprocesses, eliminating background daemon race conditions and offline trace loss.
* **[ADR-0004: Global CLI Packaging, XDG Directory Layout, and Host-Mounted Phoenix State](docs/adr/0004-xdg-paths-and-global-cli-packaging.md)** — Packages `agent-obs` via `uv tool` with XDG config/state directories (`~/.config/agent-obs/`, `~/.local/state/agent-obs/`) and a host bind-mounted Phoenix container so hooks run from any directory without polluting project workspaces.
