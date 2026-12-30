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

## 3. Global CLI Packaging & XDG Path Architecture

### a. Distribution & Execution (`uv tool`)
- `agent-obs` is designed to be installed globally via `uv tool install .` (or `uv tool install --editable .` during development) so IDE lifecycle hooks can invoke `agent-obs` from any working directory without activating a project virtual environment.
- Ensure `[project.scripts]` in `pyproject.toml` exposes `agent-obs = "agent_obs.cli:app"`.

### b. Standardized XDG Directory Layout
Never store runtime state or user configuration inside the project workspace or inside hidden IDE folders (`.gemini/`, `.claude/`, `.cursor/`). Enforce the XDG Base Directory convention across macOS and Linux using `APP_NAME = "agent-obs"`:
- **Configuration (`~/.config/agent-obs/.env`):** User-editable environment variables (`PHOENIX_COLLECTOR_ENDPOINT`, `PHOENIX_PROJECT_NAME`, `PHOENIX_API_KEY`).
  - **Config Load Precedence:** `OS Environment Variables` → `./.env` (local dev override if present) → `~/.config/agent-obs/.env` (global default).
- **Application State (`~/.local/state/agent-obs/`):** Runtime SQLite buffer (`buffer.db`) used for deduplicating hook events and tracking `transcript_full.jsonl` byte/line offsets, plus rotating logs (`agent-obs.log`).
- **Cache (`~/.cache/agent-obs/`):** Disposable temporary files safe to clear at any time.
- **Directory Auto-Creation:** Ensure `config.py` creates `~/.config/agent-obs/` and `~/.local/state/agent-obs/` automatically (`mkdir(parents=True, exist_ok=True)`) on startup if they do not exist.

### c. Diagnostic Flag (`agent-obs --show-paths`)
- Expose a `--show-paths` flag (and/or `agent-obs paths` subcommand) in `cli.py` that prints the resolved active paths for the config file, SQLite state DB, cache directory, and target Phoenix OTLP endpoint so users can verify active configuration from any directory.

### d. Telemetry Backend Separation & Storage Retention (Dockerized Arize Phoenix)
- **Protocol Isolation:** `agent-obs` communicates with Arize Phoenix strictly over OTLP/HTTP (`http://localhost:6006/v1/traces`), never by reading or writing Phoenix's internal database directly.
- **Unified Host State via Bind Mount:** A root `docker-compose.yml` runs `arizephoenix/phoenix:latest` and bind-mounts `${HOME}/.local/state/agent-obs/phoenix:/data` (with `PHOENIX_WORKING_DIR=/data`, avoiding shadowing `/phoenix/.venv` inside the container). Keeping Phoenix's `phoenix.db` alongside `buffer.db` inside `~/.local/state/agent-obs/` ensures all runtime state is visible on the host filesystem for easy disk inspection, backup, or cleanup without `docker exec`.
- **Growth & Retention Management:**
  - `buffer.db` acts as a transient write-ahead queue: rows must be pruned automatically after confirmed OTLP export (or via `agent-obs prune --days <N>`) so the local buffer stays small.
  - `--show-paths` must also display the host path to Phoenix's mounted data directory (`~/.local/state/agent-obs/phoenix`) alongside `buffer.db`.

## 4. Key Architectural Decisions (To Turn into ADRs)
1. **Decision 1, hooks with transcript_full.jsonl:** Why we combine real-time lifecycle hooks with transcript_full.jsonl parsing (because hooks lack internal thinking traces, while transcripts lack per-turn modelName and workspace context)
2. **Decision 2, openInference with arize phoenix:** Why we chose self-hosted Arize Phoenix with OpenInference conventions over SigNoz or Jaeger (lightweight single-container SQLite footprint + native LLM/thinking UI rendering vs. heavy ClickHouse infrastructure).
3. **Decision 3, stateless trace context propagation:** Why we persist trace_id and root_span_id on disk per conversation turn to reconstruct nested OTel trace trees across short-lived hook subprocesses.
4. **Decision 4, global uv tool & XDG host state architecture:** Why we install `agent-obs` globally via `uv tool` and standardize config, transient SQLite buffers, and bind-mounted Arize Phoenix storage under XDG Base Directories (`~/.config/agent-obs/`, `~/.local/state/agent-obs/`, `~/.cache/agent-obs/`) with `--show-paths` diagnostics.

## Implementation Roadmap (1 ADR = 1 Feature Branch & PR)

- [x] **Milestone 1 (`feat/hook-and-transcript-ingestion`):** Implement [ADR-0001](docs/adr/0001-hook-and-transcript-ingestion.md) — Bootstrap Python 3.12 `uv` package & `typer` CLI skeleton, lifecycle hook payload parser, and incremental `transcript_full.jsonl` merger (extracting thinking traces, tool I/O, `modelName`, and workspace context) with `pytest` unit tests over fixture transcripts.
- [x] **Milestone 2 (`feat/xdg-paths-and-global-cli-packaging`):** Implement [ADR-0004](docs/adr/0004-xdg-paths-and-global-cli-packaging.md) — Standardize `config.py` on XDG Base Directories (`~/.config/agent-obs/.env` precedence `OS env -> ./.env -> ~/.config/agent-obs/.env`, auto-created `~/.local/state/agent-obs/` and `~/.cache/agent-obs/`), add `agent-obs --show-paths`, and add root `docker-compose.yml` bind-mounting `${HOME}/.local/state/agent-obs/phoenix:/phoenix`, verified with `pytest` unit tests.
- [x] **Milestone 3 (`feat/openinference-arize-phoenix`):** Implement [ADR-0002](docs/adr/0002-openinference-arize-phoenix.md) — Build OpenInference span mapper (`CHAIN`, `LLM`, `TOOL` spans with thinking, prompt/completion, and token attributes) and `.env`-driven OTLP/HTTP exporter targeting `PHOENIX_COLLECTOR_ENDPOINT`, verified with unit tests using `InMemorySpanExporter`.
- [x] **Milestone 4 (`feat/stateless-trace-context-propagation`):** Implement [ADR-0003](docs/adr/0003-stateless-trace-context-propagation.md) — Implement SQLite trace context store and transient write-ahead span buffer (`~/.local/state/agent-obs/buffer.db`) persisting `trace_id`, `root_span_id`, and parent span stacks across ephemeral hook subprocesses with post-export pruning (`agent-obs prune --days <N>`), verified with multi-turn nested trace integration tests.
- [x] **Milestone 5 (`docs/demo-and-quickstart`):** Verify end-to-end quick start (`docker compose up -d` + `uv tool install .` + `./scripts/install.sh`) and capture `docs/assets/ai-agent-observability.png`.
