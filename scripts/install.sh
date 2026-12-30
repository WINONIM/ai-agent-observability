#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

CONFIG_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/agent-obs"
ENV_FILE="${CONFIG_DIR}/.env"
DEFAULT_TRANSCRIPTS="${HOME}/.gemini/antigravity/brain"

mkdir -p "${CONFIG_DIR}"

if [[ ! -f "${ENV_FILE}" ]]; then
  sed "s|/path/to/agent/transcripts|${DEFAULT_TRANSCRIPTS}|g" \
    "${REPO_ROOT}/.env.example" > "${ENV_FILE}"
fi

if command -v agent-obs >/dev/null 2>&1; then
  AGENT_OBS_BIN="agent-obs"
else
  AGENT_OBS_BIN="uv run --project ${REPO_ROOT} agent-obs"
fi

${AGENT_OBS_BIN} install
${AGENT_OBS_BIN} --show-paths
