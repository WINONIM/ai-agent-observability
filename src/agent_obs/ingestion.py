"""Hybrid lifecycle hook and incremental transcript_full.jsonl ingestion."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_obs.config import ConfigError, ObservabilityConfig


class IngestionError(ValueError):
    """Raised when a lifecycle hook payload is invalid or missing required fields."""


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    """Normalized tool invocation merged from transcript and/or hook payloads."""

    name: str
    arguments: dict[str, Any]
    output: str | None = None
    exit_code: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "arguments": self.arguments,
            "output": self.output,
            "exit_code": self.exit_code,
        }


@dataclass(frozen=True, slots=True)
class MergedEvent:
    """Unified turn/tool record combining real-time hook metadata and transcript entries."""

    session_id: str
    event_kind: str
    timestamp: str | None
    model_name: str | None
    workspace: str | None
    user_inputs: tuple[str, ...]
    thinking_traces: tuple[str, ...]
    model_outputs: tuple[str, ...]
    tool_calls: tuple[ToolCallRecord, ...]
    input_tokens: int
    cache_read_tokens: int
    output_tokens: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "event_kind": self.event_kind,
            "timestamp": self.timestamp,
            "model_name": self.model_name,
            "workspace": self.workspace,
            "user_inputs": list(self.user_inputs),
            "thinking_traces": list(self.thinking_traces),
            "model_outputs": list(self.model_outputs),
            "tool_calls": [tool.to_dict() for tool in self.tool_calls],
            "input_tokens": self.input_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "output_tokens": self.output_tokens,
        }


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Result of ingesting one hook event plus incremental transcript bytes."""

    event: MergedEvent
    next_offset: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event.to_dict(),
            "next_offset": self.next_offset,
        }


def _parse_hook_payload(raw_payload: str | bytes | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(raw_payload, Mapping):
        return raw_payload
    text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestionError(f"Invalid hook JSON payload: {exc.msg}") from exc
    if not isinstance(parsed, Mapping):
        raise IngestionError("Hook JSON payload must be a JSON object.")
    return parsed


def _resolve_transcript_path(
    payload: Mapping[str, Any], config: ObservabilityConfig, session_id: str
) -> Path:
    explicit = payload.get("transcript_path")
    if isinstance(explicit, str) and explicit.strip():
        return Path(explicit.strip())

    if config.transcript_dir is None:
        raise ConfigError("Missing required environment variable AGENT_OBS_TRANSCRIPT_DIR.")

    candidates = (
        config.transcript_dir / session_id / ".system_generated" / "logs" / "transcript_full.jsonl",
        config.transcript_dir / session_id / "transcript_full.jsonl",
        config.transcript_dir / "transcript_full.jsonl",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def ingest_hook_event(
    raw_payload: str | bytes | Mapping[str, Any],
    *,
    config: ObservabilityConfig,
    byte_offset: int = 0,
) -> IngestionResult:
    """Parse a lifecycle hook payload and merge newly appended transcript_full.jsonl lines."""
    if byte_offset < 0:
        raise IngestionError("byte_offset must be non-negative.")

    payload = _parse_hook_payload(raw_payload)
    session_id = str(payload.get("session_id") or payload.get("conversation_id") or "").strip()
    if not session_id:
        raise IngestionError("Hook payload missing required 'session_id'.")

    event_kind = str(
        payload.get("hook_event_name") or payload.get("event_name") or payload.get("event") or ""
    ).strip()
    if not event_kind:
        raise IngestionError("Hook payload missing required 'hook_event_name'.")
    timestamp = payload.get("timestamp")
    hook_model = payload.get("modelName") or payload.get("model")
    workspace = payload.get("workspace") or payload.get("cwd")

    transcript_path = _resolve_transcript_path(payload, config, session_id)
    rows: list[Mapping[str, Any]] = []
    next_offset = byte_offset

    if transcript_path.is_file():
        with transcript_path.open("rb") as handle:
            handle.seek(byte_offset)
            raw_chunk = handle.read()
        consumed_bytes = 0
        for raw_line in raw_chunk.splitlines(keepends=True):
            has_newline = raw_line.endswith((b"\n", b"\r"))
            stripped = raw_line.strip()
            if not stripped:
                if has_newline:
                    consumed_bytes += len(raw_line)
                continue
            try:
                item = json.loads(stripped.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                if has_newline:
                    consumed_bytes += len(raw_line)
                    continue
                break
            consumed_bytes += len(raw_line)
            if isinstance(item, Mapping):
                rows.append(item)
        next_offset = byte_offset + consumed_bytes

    user_inputs: list[str] = []
    thinking_traces: list[str] = []
    model_outputs: list[str] = []
    completed_tools: list[ToolCallRecord] = []
    pending_tools: deque[tuple[str, dict[str, Any]]] = deque()
    transcript_model: str | None = None
    input_tokens = 0
    cache_read_tokens = 0
    output_tokens = 0

    for row in rows:
        row_type = row.get("type")
        if row_type == "USER_INPUT":
            content = row.get("content")
            if isinstance(content, str) and content:
                user_inputs.append(content)
        elif row_type == "PLANNER_RESPONSE":
            if transcript_model is None and isinstance(row.get("model"), str):
                transcript_model = row["model"]
            thinking = row.get("thinking") or row.get("thought")
            if isinstance(thinking, str) and thinking:
                thinking_traces.append(thinking)
            content = row.get("content")
            if isinstance(content, str) and content:
                model_outputs.append(content)
            input_tokens += int(row.get("input_tokens") or 0)
            cache_read_tokens += int(row.get("cache_read_tokens") or 0)
            output_tokens += int(row.get("output_tokens") or 0)
            raw_calls = row.get("tool_calls")
            if isinstance(raw_calls, list):
                for call in raw_calls:
                    if isinstance(call, Mapping) and isinstance(call.get("name"), str):
                        args = call.get("args")
                        norm_args = dict(args) if isinstance(args, Mapping) else {}
                        pending_tools.append((call["name"], norm_args))
        elif row_type == "GENERIC" and pending_tools:
            tool_name, tool_args = pending_tools.popleft()
            raw_output = row.get("content")
            raw_exit = row.get("exit_code")
            completed_tools.append(
                ToolCallRecord(
                    name=tool_name,
                    arguments=tool_args,
                    output=raw_output if isinstance(raw_output, str) else None,
                    exit_code=int(raw_exit) if isinstance(raw_exit, int) else None,
                )
            )

    while pending_tools:
        tool_name, tool_args = pending_tools.popleft()
        completed_tools.append(ToolCallRecord(name=tool_name, arguments=tool_args))

    hook_tool_name = payload.get("tool_name")
    if not completed_tools and isinstance(hook_tool_name, str) and hook_tool_name.strip():
        raw_input = payload.get("tool_input")
        norm_input = dict(raw_input) if isinstance(raw_input, Mapping) else {}
        raw_resp = payload.get("tool_response")
        if isinstance(raw_resp, str):
            norm_resp: str | None = raw_resp
        elif raw_resp is not None:
            norm_resp = json.dumps(raw_resp)
        else:
            norm_resp = None
        raw_exit = payload.get("exit_code")
        completed_tools.append(
            ToolCallRecord(
                name=hook_tool_name.strip(),
                arguments=norm_input,
                output=norm_resp,
                exit_code=int(raw_exit) if isinstance(raw_exit, int) else None,
            )
        )

    resolved_model = str(hook_model) if hook_model else transcript_model

    return IngestionResult(
        event=MergedEvent(
            session_id=session_id,
            event_kind=event_kind,
            timestamp=str(timestamp) if timestamp else None,
            model_name=resolved_model,
            workspace=str(workspace) if workspace else None,
            user_inputs=tuple(user_inputs),
            thinking_traces=tuple(thinking_traces),
            model_outputs=tuple(model_outputs),
            tool_calls=tuple(completed_tools),
            input_tokens=input_tokens,
            cache_read_tokens=cache_read_tokens,
            output_tokens=output_tokens,
        ),
        next_offset=next_offset,
    )
