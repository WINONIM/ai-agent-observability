"""XDG Base Directory and environment-driven configuration for agent-obs."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "agent-obs"
DEFAULT_PHOENIX_ENDPOINT = "http://localhost:6006/v1/traces"
DEFAULT_PHOENIX_PROJECT_NAME = "ai-agent-observability"
FORBIDDEN_STATE_SEGMENTS = frozenset({".gemini", ".claude", ".cursor", ".github"})


class ConfigError(ValueError):
    """Raised when runtime configuration is missing or violates directory boundaries."""


def _validate_not_in_forbidden_dir(path: Path, label: str) -> None:
    forbidden = next((part for part in path.parts if part in FORBIDDEN_STATE_SEGMENTS), None)
    if forbidden is not None:
        raise ConfigError(f"{label} cannot point inside forbidden directory '{forbidden}'.")


def _parse_dotenv(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, raw_val = line.split("=", 1)
        key = key.strip()
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        if key:
            parsed[key] = val
    return parsed


@dataclass(frozen=True, slots=True)
class ObservabilityConfig:
    """Resolved XDG paths and telemetry configuration for agent-obs."""

    state_dir: Path
    transcript_dir: Path | None = None
    config_dir: Path | None = None
    config_file: Path | None = None
    sqlite_path: Path = field(init=False)
    log_path: Path = field(init=False)
    phoenix_data_dir: Path = field(init=False)
    cache_dir: Path | None = None
    phoenix_endpoint: str = DEFAULT_PHOENIX_ENDPOINT
    phoenix_project_name: str = DEFAULT_PHOENIX_PROJECT_NAME
    phoenix_api_key: str | None = None
    explicit_sqlite_path: Path | None = None

    def __post_init__(self) -> None:
        resolved_sqlite = (
            self.explicit_sqlite_path
            if self.explicit_sqlite_path is not None
            else self.state_dir / "buffer.db"
        )
        object.__setattr__(self, "sqlite_path", resolved_sqlite)
        object.__setattr__(self, "log_path", self.state_dir / "agent-obs.log")
        object.__setattr__(self, "phoenix_data_dir", self.state_dir / "phoenix")

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        cwd: Path | None = None,
    ) -> ObservabilityConfig:
        os_env = os.environ if env is None else env
        work_dir = Path.cwd() if cwd is None else cwd
        home_raw = os_env.get("HOME", "").strip()
        home_dir = Path(home_raw) if home_raw else Path.home()

        xdg_config_base = Path(os_env.get("XDG_CONFIG_HOME", "").strip() or (home_dir / ".config"))
        xdg_state_base = Path(
            os_env.get("XDG_STATE_HOME", "").strip() or (home_dir / ".local" / "state")
        )
        xdg_cache_base = Path(os_env.get("XDG_CACHE_HOME", "").strip() or (home_dir / ".cache"))

        config_dir = xdg_config_base / APP_NAME
        config_file = config_dir / ".env"
        local_dotenv = work_dir / ".env"

        merged: dict[str, str] = {}
        merged.update(_parse_dotenv(config_file))
        merged.update(_parse_dotenv(local_dotenv))
        merged.update(os_env)

        raw_state_dir = merged.get("AGENT_OBS_STATE_DIR", "").strip()
        state_dir = Path(raw_state_dir) if raw_state_dir else (xdg_state_base / APP_NAME)
        cache_dir = xdg_cache_base / APP_NAME

        raw_sqlite_path = merged.get("AGENT_OBS_SQLITE_PATH", "").strip()
        explicit_sqlite = Path(raw_sqlite_path) if raw_sqlite_path else None

        for target, label in (
            (config_dir, "XDG config directory"),
            (state_dir, "AGENT_OBS_STATE_DIR"),
            (cache_dir, "XDG cache directory"),
        ):
            _validate_not_in_forbidden_dir(target, label)
        if explicit_sqlite is not None:
            _validate_not_in_forbidden_dir(explicit_sqlite, "AGENT_OBS_SQLITE_PATH")

        for directory in (config_dir, state_dir, state_dir / "phoenix", cache_dir):
            directory.mkdir(parents=True, exist_ok=True)

        raw_transcript = merged.get("AGENT_OBS_TRANSCRIPT_DIR", "").strip()
        transcript_dir = Path(raw_transcript) if raw_transcript else None

        endpoint = merged.get("PHOENIX_COLLECTOR_ENDPOINT", "").strip() or DEFAULT_PHOENIX_ENDPOINT
        project_name = (
            merged.get("PHOENIX_PROJECT_NAME", "").strip() or DEFAULT_PHOENIX_PROJECT_NAME
        )
        raw_api_key = merged.get("PHOENIX_API_KEY", "").strip()
        api_key = raw_api_key or None

        return cls(
            transcript_dir=transcript_dir,
            config_dir=config_dir,
            config_file=config_file,
            state_dir=state_dir,
            cache_dir=cache_dir,
            phoenix_endpoint=endpoint,
            phoenix_project_name=project_name,
            phoenix_api_key=api_key,
            explicit_sqlite_path=explicit_sqlite,
        )
