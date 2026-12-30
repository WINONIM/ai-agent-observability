from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_docker_compose_mounts_xdg_phoenix_state_and_exposes_otlp_port() -> None:
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file()

    content = compose_path.read_text(encoding="utf-8")
    assert "arizephoenix/phoenix:latest" in content
    assert "6006:6006" in content
    assert "PHOENIX_WORKING_DIR=/data" in content
    assert "PHOENIX_ENABLE_AUTH=false" in content
    assert "${HOME}/.local/state/agent-obs/phoenix:/data" in content


def test_env_example_documents_xdg_defaults_without_workspace_state_pollution() -> None:
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces" in env_example
    assert "PHOENIX_PROJECT_NAME=ai-agent-observability" in env_example
    assert "AGENT_OBS_STATE_DIR=.agent-observability" not in env_example


def test_readme_demo_screenshot_asset_exists_and_is_valid_png() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    rel_asset = "docs/assets/ai-agent-observability.png"
    assert rel_asset in readme

    asset_path = REPO_ROOT / rel_asset
    assert asset_path.is_file()
    raw = asset_path.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(raw) > 1024
