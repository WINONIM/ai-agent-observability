import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_obs.cli import app
from agent_obs.installer import HOOK_EVENTS, InstallerError, install_gemini_hooks

runner = CliRunner()


def test_install_gemini_hooks_merges_preserving_existing_settings_and_is_idempotent(
    tmp_path: Path,
) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "theme": "Default",
                "hooks": {
                    "BeforeTool": [
                        {
                            "matcher": "write_file",
                            "hooks": [
                                {
                                    "name": "secret-scanner",
                                    "type": "command",
                                    "command": "scan-secrets",
                                }
                            ],
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )

    first_changed = install_gemini_hooks(settings_path)
    assert first_changed is True

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert data["theme"] == "Default"
    assert len(data["hooks"]["BeforeTool"]) == 2

    for event_name in HOOK_EVENTS:
        entries = data["hooks"][event_name]
        commands = [hook["command"] for group in entries for hook in group.get("hooks", [])]
        assert commands.count("agent-obs hook") == 1

    # Running a second time is a no-op with zero duplicate entries
    second_changed = install_gemini_hooks(settings_path)
    assert second_changed is False


def test_install_gemini_hooks_rejects_malformed_json_without_overwriting(tmp_path: Path) -> None:
    settings_path = tmp_path / "broken-settings.json"
    settings_path.write_text("{not-valid-json", encoding="utf-8")

    with pytest.raises(InstallerError, match="Invalid JSON"):
        install_gemini_hooks(settings_path)

    assert settings_path.read_text(encoding="utf-8") == "{not-valid-json"


def test_cli_install_uses_gemini_settings_path_env(tmp_path: Path) -> None:
    settings_path = tmp_path / "custom-gemini" / "settings.json"
    env = {
        "HOME": str(tmp_path / "home"),
        "GEMINI_SETTINGS_PATH": str(settings_path),
    }

    res = runner.invoke(app, ["install"], env=env)
    assert res.exit_code == 0
    assert settings_path.is_file()
    parsed = json.loads(settings_path.read_text(encoding="utf-8"))
    assert set(HOOK_EVENTS).issubset(parsed["hooks"].keys())


def test_install_sh_bootstraps_xdg_env_registers_hooks_and_preserves_custom_env(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script_path = repo_root / "scripts" / "install.sh"
    fake_home = tmp_path / "home"
    venv_bin = str(Path(sys.executable).parent)

    env = {
        "HOME": str(fake_home),
        "PATH": f"{venv_bin}{os.pathsep}{os.environ.get('PATH', '')}",
    }

    first_run = subprocess.run(
        [str(script_path)],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first_run.returncode == 0, first_run.stderr
    assert "Phoenix endpoint:" in first_run.stdout

    xdg_env_file = fake_home / ".config" / "agent-obs" / ".env"
    assert xdg_env_file.is_file()
    assert str(fake_home / ".gemini" / "antigravity" / "brain") in xdg_env_file.read_text(
        encoding="utf-8"
    )

    gemini_settings = fake_home / ".gemini" / "settings.json"
    assert gemini_settings.is_file()
    hooks_data = json.loads(gemini_settings.read_text(encoding="utf-8"))
    assert set(HOOK_EVENTS).issubset(hooks_data["hooks"].keys())

    # Customizing ~/.config/agent-obs/.env is preserved on subsequent runs
    xdg_env_file.write_text(
        "PHOENIX_PROJECT_NAME=custom-preserved-project\n",
        encoding="utf-8",
    )
    second_run = subprocess.run(
        [str(script_path)],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second_run.returncode == 0, second_run.stderr
    assert "custom-preserved-project" in xdg_env_file.read_text(encoding="utf-8")
