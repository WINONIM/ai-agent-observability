from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_docker_compose_mounts_xdg_phoenix_state_and_exposes_otlp_port() -> None:
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file()

    content = compose_path.read_text(encoding="utf-8")
    assert "arizephoenix/phoenix:latest" in content
    assert "6006:6006" in content
    assert "PHOENIX_WORKING_DIR=/phoenix" in content
    assert "${HOME}/.local/state/agent-obs/phoenix:/phoenix" in content


def test_env_example_documents_xdg_defaults_without_workspace_state_pollution() -> None:
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces" in env_example
    assert "PHOENIX_PROJECT_NAME=ai-agent-observability" in env_example
    assert "AGENT_OBS_STATE_DIR=.agent-observability" not in env_example
