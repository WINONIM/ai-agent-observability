import json
from pathlib import Path

import pytest

from agent_obs.config import ObservabilityConfig
from agent_obs.ingestion import IngestionError, ingest_hook_event


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row) + "\n" for row in rows)
    path.write_text(payload, encoding="utf-8")


def test_merges_hook_metadata_with_transcript_thinking_and_tool_io(tmp_path: Path) -> None:
    transcript_dir = tmp_path / "brain"
    session_id = "session-001"
    transcript_file = (
        transcript_dir / session_id / ".system_generated" / "logs" / "transcript_full.jsonl"
    )
    rows: list[dict[str, object]] = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-12-29T21:43:03Z",
            "content": "Inspect SPEC.md and list skills.",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-29T21:43:04Z",
            "input_tokens": 1200,
            "cache_read_tokens": 300,
            "output_tokens": 85,
            "thinking": "Need to read SPEC.md first and check .agents/skills.",
            "tool_calls": [
                {"name": "read_file", "args": {"Path": "SPEC.md"}},
            ],
        },
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "GENERIC",
            "status": "DONE",
            "exit_code": 0,
            "created_at": "2026-12-29T21:43:05Z",
            "content": "# Project Specification",
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-12-29T21:43:06Z",
            "input_tokens": 1400,
            "cache_read_tokens": 1100,
            "output_tokens": 60,
            "thinking": "Summarize SPEC.md clearly for the user.",
            "content": "Confirmed SPEC.md is present.",
        },
    ]
    _write_jsonl(transcript_file, rows)

    config = ObservabilityConfig(
        transcript_dir=transcript_dir,
        state_dir=tmp_path / ".agent-observability",
    )
    hook_payload = json.dumps(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "timestamp": "2026-12-29T21:43:06Z",
            "modelName": "gemini-2.5-pro",
            "cwd": "/workspace/demo-project",
        }
    )

    result = ingest_hook_event(hook_payload, config=config, byte_offset=0)

    assert result.next_offset == transcript_file.stat().st_size
    assert result.event.session_id == "session-001"
    assert result.event.event_kind == "AfterAgent"
    assert result.event.model_name == "gemini-2.5-pro"
    assert result.event.workspace == "/workspace/demo-project"
    assert result.event.user_inputs == ("Inspect SPEC.md and list skills.",)
    assert result.event.thinking_traces == (
        "Need to read SPEC.md first and check .agents/skills.",
        "Summarize SPEC.md clearly for the user.",
    )
    assert result.event.model_outputs == ("Confirmed SPEC.md is present.",)
    assert len(result.event.tool_calls) == 1
    assert result.event.tool_calls[0].name == "read_file"
    assert result.event.tool_calls[0].arguments == {"Path": "SPEC.md"}
    assert result.event.tool_calls[0].output == "# Project Specification"
    assert result.event.tool_calls[0].exit_code == 0
    assert result.event.input_tokens == 2600
    assert result.event.cache_read_tokens == 1400
    assert result.event.output_tokens == 145


def test_incremental_offset_skips_prior_turns_and_preserves_partial_trailing_line(
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "brain"
    session_id = "session-incremental"
    transcript_file = transcript_dir / session_id / "transcript_full.jsonl"
    _write_jsonl(
        transcript_file,
        [
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "thinking": "Turn 1 reasoning.",
                "content": "Turn 1 answer.",
                "input_tokens": 100,
                "output_tokens": 20,
            }
        ],
    )
    config = ObservabilityConfig(
        transcript_dir=transcript_dir,
        state_dir=tmp_path / ".agent-observability",
    )
    hook = {
        "session_id": session_id,
        "hook_event_name": "AfterAgent",
        "modelName": "gemini-2.5-pro",
    }

    first = ingest_hook_event(hook, config=config, byte_offset=0)
    assert first.event.thinking_traces == ("Turn 1 reasoning.",)

    # Append a complete Turn 2 line plus an unterminated mid-write fragment
    turn2_line = (
        json.dumps(
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "thinking": "Turn 2 reasoning.",
                "content": "Turn 2 answer.",
                "input_tokens": 150,
                "output_tokens": 30,
            }
        )
        + "\n"
    )
    partial_fragment = '{"step_index": 2, "type": "PLANNER_RESPONSE", "thinking": "Turn 3 mid-flush'
    with transcript_file.open("ab") as handle:
        handle.write((turn2_line + partial_fragment).encode("utf-8"))

    second = ingest_hook_event(hook, config=config, byte_offset=first.next_offset)
    assert second.event.thinking_traces == ("Turn 2 reasoning.",)
    assert second.event.model_outputs == ("Turn 2 answer.",)
    assert second.event.input_tokens == 150

    # Finish flushing the partial line and confirm the next hook reads it cleanly
    remainder = ' complete."}\n'
    with transcript_file.open("ab") as handle:
        handle.write(remainder.encode("utf-8"))

    third = ingest_hook_event(hook, config=config, byte_offset=second.next_offset)
    assert third.event.thinking_traces == ("Turn 3 mid-flush complete.",)
    assert third.next_offset == transcript_file.stat().st_size


def test_captures_after_tool_hook_payload_when_transcript_file_absent(tmp_path: Path) -> None:
    config = ObservabilityConfig(
        transcript_dir=tmp_path / "missing-transcripts",
        state_dir=tmp_path / ".agent-observability",
    )
    hook_payload = {
        "session_id": "session-tool-only",
        "hook_event_name": "AfterTool",
        "timestamp": "2026-12-29T22:00:00Z",
        "modelName": "gemini-2.5-flash",
        "cwd": "/workspace/app",
        "tool_name": "run_command",
        "tool_input": {"CommandLine": "pytest"},
        "tool_response": "4 passed in 0.02s",
        "exit_code": 0,
    }

    result = ingest_hook_event(hook_payload, config=config, byte_offset=0)

    assert result.next_offset == 0
    assert len(result.event.tool_calls) == 1
    assert result.event.tool_calls[0].name == "run_command"
    assert result.event.tool_calls[0].arguments == {"CommandLine": "pytest"}
    assert result.event.tool_calls[0].output == "4 passed in 0.02s"
    assert result.event.tool_calls[0].exit_code == 0


@pytest.mark.parametrize(
    ("bad_payload", "offset", "expected_message"),
    [
        ("not-json", 0, "Invalid hook JSON"),
        ({"hook_event_name": "AfterAgent"}, 0, "session_id"),
        ({"session_id": "s-1"}, 0, "hook_event_name"),
        ({"session_id": "s-1", "hook_event_name": "AfterAgent"}, -1, "byte_offset"),
    ],
)
def test_rejects_invalid_hook_payload_or_negative_offset(
    tmp_path: Path,
    bad_payload: str | dict[str, object],
    offset: int,
    expected_message: str,
) -> None:
    config = ObservabilityConfig(
        transcript_dir=tmp_path / "brain",
        state_dir=tmp_path / ".agent-observability",
    )
    with pytest.raises(IngestionError, match=expected_message):
        ingest_hook_event(bad_payload, config=config, byte_offset=offset)
