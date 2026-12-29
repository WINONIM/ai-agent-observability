"""Environment-driven runtime configuration for agent observability."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STATE_DIR = ".agent-observability"
FORBIDDEN_STATE_SEGMENTS = frozenset({".gemini", ".claude", ".cursor", ".github"})


class ConfigError(ValueError):
    """Raised when runtime configuration is missing or violates workspace boundaries."""


@dataclass(frozen=True, slots=True)
class ObservabilityConfig:
    """Validated runtime directories resolved strictly from environment variables."""

    transcript_dir: Path
    state_dir: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ObservabilityConfig:
        source = os.environ if env is None else env
        raw_transcript_dir = source.get("AGENT_OBS_TRANSCRIPT_DIR", "").strip()
        if not raw_transcript_dir:
            raise ConfigError("Missing required environment variable AGENT_OBS_TRANSCRIPT_DIR.")

        raw_state_dir = source.get("AGENT_OBS_STATE_DIR", DEFAULT_STATE_DIR).strip() or (
            DEFAULT_STATE_DIR
        )
        state_dir = Path(raw_state_dir)
        forbidden = next(
            (part for part in state_dir.parts if part in FORBIDDEN_STATE_SEGMENTS), None
        )
        if forbidden is not None:
            raise ConfigError(
                f"AGENT_OBS_STATE_DIR cannot point inside forbidden directory '{forbidden}'."
            )

        return cls(
            transcript_dir=Path(raw_transcript_dir),
            state_dir=state_dir,
        )
