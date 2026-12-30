from pathlib import Path

import pytest

ISOLATED_ENV_VARS = (
    "XDG_CONFIG_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "AGENT_OBS_TRANSCRIPT_DIR",
    "AGENT_OBS_STATE_DIR",
    "AGENT_OBS_SQLITE_PATH",
    "PHOENIX_COLLECTOR_ENDPOINT",
    "PHOENIX_PROJECT_NAME",
    "PHOENIX_API_KEY",
    "GEMINI_SETTINGS_PATH",
)


@pytest.fixture(autouse=True)
def isolate_runtime_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Prevent host or CI runner XDG_* / AGENT_OBS_* variables from leaking into tests."""
    for var in ISOLATED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "isolated-home"))
