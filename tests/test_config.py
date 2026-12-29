from pathlib import Path

import pytest

from agent_obs.config import ConfigError, ObservabilityConfig


def test_from_env_loads_transcript_and_state_directories(tmp_path: Path) -> None:
    transcripts = tmp_path / "transcripts"
    state = tmp_path / "state"

    config = ObservabilityConfig.from_env(
        {
            "AGENT_OBS_TRANSCRIPT_DIR": str(transcripts),
            "AGENT_OBS_STATE_DIR": str(state),
        }
    )

    assert config.transcript_dir == transcripts
    assert config.state_dir == state


def test_from_env_requires_transcript_dir() -> None:
    with pytest.raises(ConfigError, match="AGENT_OBS_TRANSCRIPT_DIR"):
        ObservabilityConfig.from_env({})


@pytest.mark.parametrize("hidden_folder", [".gemini", ".claude", ".cursor", ".github"])
def test_from_env_rejects_state_dir_inside_hidden_agent_folders(
    tmp_path: Path, hidden_folder: str
) -> None:
    with pytest.raises(ConfigError, match=hidden_folder):
        ObservabilityConfig.from_env(
            {
                "AGENT_OBS_TRANSCRIPT_DIR": str(tmp_path / "transcripts"),
                "AGENT_OBS_STATE_DIR": str(tmp_path / hidden_folder / "obs-state"),
            }
        )
