from pathlib import Path

import pytest

from agent_obs.config import ConfigError, ObservabilityConfig


def test_from_env_resolves_and_autocreates_xdg_directories(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    work_dir = tmp_path / "workspace"
    work_dir.mkdir(parents=True)

    config = ObservabilityConfig.from_env({"HOME": str(fake_home)}, cwd=work_dir)

    assert config.config_dir == fake_home / ".config" / "agent-obs"
    assert config.config_file == fake_home / ".config" / "agent-obs" / ".env"
    assert config.state_dir == fake_home / ".local" / "state" / "agent-obs"
    assert config.sqlite_path == fake_home / ".local" / "state" / "agent-obs" / "buffer.db"
    assert config.log_path == fake_home / ".local" / "state" / "agent-obs" / "agent-obs.log"
    assert config.phoenix_data_dir == fake_home / ".local" / "state" / "agent-obs" / "phoenix"
    assert config.cache_dir == fake_home / ".cache" / "agent-obs"
    assert config.phoenix_endpoint == "http://localhost:6006/v1/traces"
    assert config.phoenix_project_name == "ai-agent-observability"
    assert config.phoenix_api_key is None
    assert config.transcript_dir is None

    assert config.config_dir.is_dir()
    assert config.state_dir.is_dir()
    assert config.phoenix_data_dir.is_dir()
    assert config.cache_dir.is_dir()


@pytest.mark.parametrize("hidden_folder", [".gemini", ".claude", ".cursor", ".github"])
def test_from_env_rejects_paths_inside_hidden_agent_folders(
    tmp_path: Path, hidden_folder: str
) -> None:
    with pytest.raises(ConfigError, match=hidden_folder):
        ObservabilityConfig.from_env(
            {
                "HOME": str(tmp_path / "home"),
                "AGENT_OBS_STATE_DIR": str(tmp_path / hidden_folder / "obs-state"),
            },
            cwd=tmp_path,
        )


def test_three_tier_dotenv_precedence_os_over_local_over_global(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    work_dir = tmp_path / "project"
    global_cfg_dir = fake_home / ".config" / "agent-obs"
    global_cfg_dir.mkdir(parents=True)
    work_dir.mkdir(parents=True)

    (global_cfg_dir / ".env").write_text(
        "\n".join(
            [
                "# Global defaults",
                "PHOENIX_COLLECTOR_ENDPOINT=http://global-phoenix:6006/v1/traces",
                "PHOENIX_PROJECT_NAME=global-project",
                "PHOENIX_API_KEY='global-key'",
                f"AGENT_OBS_TRANSCRIPT_DIR={tmp_path / 'global-transcripts'}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    (work_dir / ".env").write_text(
        "\n".join(
            [
                "# Local workspace override",
                "PHOENIX_COLLECTOR_ENDPOINT=http://local-phoenix:6006/v1/traces",
                'export PHOENIX_PROJECT_NAME="local-project"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    config = ObservabilityConfig.from_env(
        {
            "HOME": str(fake_home),
            "PHOENIX_COLLECTOR_ENDPOINT": "http://os-env-phoenix:6006/v1/traces",
        },
        cwd=work_dir,
    )

    assert config.phoenix_endpoint == "http://os-env-phoenix:6006/v1/traces"
    assert config.phoenix_project_name == "local-project"
    assert config.phoenix_api_key == "global-key"
    assert config.transcript_dir == tmp_path / "global-transcripts"


def test_respects_custom_xdg_base_directory_env_vars(tmp_path: Path) -> None:
    xdg_cfg = tmp_path / "custom-cfg"
    xdg_state = tmp_path / "custom-state"
    xdg_cache = tmp_path / "custom-cache"

    config = ObservabilityConfig.from_env(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(xdg_cfg),
            "XDG_STATE_HOME": str(xdg_state),
            "XDG_CACHE_HOME": str(xdg_cache),
        },
        cwd=tmp_path,
    )

    assert config.config_dir == xdg_cfg / "agent-obs"
    assert config.state_dir == xdg_state / "agent-obs"
    assert config.phoenix_data_dir == xdg_state / "agent-obs" / "phoenix"
    assert config.cache_dir == xdg_cache / "agent-obs"
