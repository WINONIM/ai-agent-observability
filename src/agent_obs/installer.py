"""Idempotent Gemini CLI lifecycle hook installer."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HOOK_EVENTS = ("BeforeAgent", "BeforeTool", "AfterTool", "AfterAgent")


class InstallerError(ValueError):
    """Raised when an existing Gemini CLI settings.json file cannot be parsed."""


def resolve_gemini_settings_path(env: Mapping[str, str] | None = None) -> Path:
    """Resolve target Gemini CLI settings.json path from env or HOME."""
    source = os.environ if env is None else env
    explicit = source.get("GEMINI_SETTINGS_PATH", "").strip()
    if explicit:
        return Path(explicit)
    home_raw = source.get("HOME", "").strip()
    home_dir = Path(home_raw) if home_raw else Path.home()
    return home_dir / ".gemini" / "settings.json"


def install_gemini_hooks(
    settings_path: Path,
    *,
    command: str = "agent-obs hook",
) -> bool:
    """Idempotently merge agent-obs lifecycle hooks into Gemini CLI settings.json."""
    if settings_path.is_file():
        raw_text = settings_path.read_text(encoding="utf-8")
        try:
            loaded = json.loads(raw_text) if raw_text.strip() else {}
        except json.JSONDecodeError as exc:
            raise InstallerError(f"Invalid JSON in {settings_path}: {exc.msg}") from exc
        if not isinstance(loaded, dict):
            raise InstallerError(f"Expected JSON object in {settings_path}.")
        settings: dict[str, Any] = loaded
    else:
        settings = {}

    hooks_root = settings.get("hooks")
    if hooks_root is None:
        hooks_map: dict[str, Any] = {}
        settings["hooks"] = hooks_map
    elif isinstance(hooks_root, dict):
        hooks_map = hooks_root
    else:
        raise InstallerError(f"Expected 'hooks' in {settings_path} to be a JSON object.")

    changed = False
    for event_name in HOOK_EVENTS:
        existing_groups = hooks_map.get(event_name)
        if existing_groups is None:
            group_list: list[dict[str, Any]] = []
            hooks_map[event_name] = group_list
        elif isinstance(existing_groups, list):
            group_list = existing_groups
        else:
            raise InstallerError(f"Expected 'hooks.{event_name}' to be a JSON list.")

        already_present = any(
            isinstance(group, Mapping)
            and isinstance(group.get("hooks"), list)
            and any(
                isinstance(entry, Mapping) and entry.get("command") == command
                for entry in group["hooks"]
            )
            for group in group_list
        )
        if not already_present:
            group_list.append(
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "name": "agent-obs",
                            "type": "command",
                            "command": command,
                        }
                    ],
                }
            )
            changed = True

    if changed or not settings_path.is_file():
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        return True
    return False
