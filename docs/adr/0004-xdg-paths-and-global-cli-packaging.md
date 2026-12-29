# ADR-0004: Global CLI Packaging, XDG Directory Layout, and Host-Mounted Phoenix State

- **Status:** Accepted
- **Date:** 2026-12-29

## Context
IDE and CLI agent lifecycle hooks fire from arbitrary target repositories where `ai-agent-observability`'s virtual environment is not active. Storing `.env` files, SQLite buffers (`buffer.db`), or Docker volumes inside whichever project workspace the user happens to be debugging—or inside hidden agent directories (`.gemini/`, `.claude/`, `.cursor/`)—pollutes target git working trees, scatters telemetry state across repositories, and hides Arize Phoenix's SQLite database inside opaque Docker volumes.

## Decision
We package `agent-obs` as a globally callable `uv tool` CLI (`agent-obs = "agent_obs.cli:app"`) and standardize all host configuration, transient buffers, and Dockerized Phoenix persistence on the **XDG Base Directory** layout (`APP_NAME = "agent-obs"`):
1. **Layered Configuration (`~/.config/agent-obs/.env`):** Load runtime settings in precedence order `OS Environment Variables` → `./.env` (local dev override) → `~/.config/agent-obs/.env` (global default), auto-creating config and state directories on startup.
2. **Unified Host State (`~/.local/state/agent-obs/`) & Cache (`~/.cache/agent-obs/`):** Store the transient write-ahead `buffer.db` and rotating `agent-obs.log` alongside a bind-mounted `${HOME}/.local/state/agent-obs/phoenix:/phoenix` directory (`PHOENIX_WORKING_DIR=/phoenix`) in root `docker-compose.yml`, while communicating strictly over OTLP/HTTP (`http://localhost:6006/v1/traces`) and pruning exported rows from `buffer.db`.
3. **Path Diagnostics (`agent-obs --show-paths`):** Expose a CLI flag printing active resolved paths for config, `buffer.db`, cache, Phoenix host data directory, and target OTLP endpoint from any working directory.

## Alternatives Considered & Trade-offs
- **Option A — Global `uv tool` + XDG Base Directories + Host Bind-Mounted Phoenix (Chosen):** Invocable by hooks from any repo without `venv` activation, zero target-workspace pollution, and single-directory host inspection/backup/cleanup (`~/.local/state/agent-obs/`) for both `buffer.db` and Phoenix state. We accept managing three-tier `.env` precedence and host bind-mount path resolution.
- **Option B — Workspace-Relative `.agent-observability/` & `.env` per Repo (Rejected):** Forces users to duplicate `.env` files and `.gitignore` rules across every repository they debug and fragments trace buffers across directories.
- **Option C — Named Docker Volumes + Hidden IDE Config Folders (`.gemini/` / `.claude/`) (Rejected):** Violates agent config folder boundaries and buries `phoenix.db` inside Docker's virtual disk, requiring `docker exec` for routine inspection or disk cleanup.
