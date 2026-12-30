import json
import time
from collections.abc import Sequence
from pathlib import Path

import pytest
from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_obs.buffer import (
    flush_pending_spans,
    handle_lifecycle_hook,
    prune_stale_records,
)
from agent_obs.config import ObservabilityConfig


def _append_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def test_reconstructs_nested_trace_tree_and_advances_offset_across_subprocesses(
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "brain"
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    config = ObservabilityConfig(
        transcript_dir=transcript_dir,
        state_dir=state_dir,
        phoenix_project_name="nested-trace-proj",
    )
    session_id = "sess-multi-proc"
    transcript_file = transcript_dir / session_id / "transcript_full.jsonl"

    turn1_exporter = InMemorySpanExporter()

    # Subprocess 1: BeforeAgent starts Turn 1
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "BeforeAgent",
            "timestamp": "2026-12-29T22:00:00Z",
            "modelName": "gemini-2.5-pro",
            "cwd": "/workspace/app",
        },
        config=config,
        exporter=turn1_exporter,
    )

    # Subprocess 2: BeforeTool pushes outer tool frame onto parent_span_stack
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "BeforeTool",
            "timestamp": "2026-12-29T22:00:01Z",
            "tool_name": "invoke_subagent",
            "tool_input": {"Role": "Researcher"},
        },
        config=config,
        exporter=turn1_exporter,
    )

    # Subprocess 3: BeforeTool pushes nested inner tool frame under invoke_subagent
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "BeforeTool",
            "timestamp": "2026-12-29T22:00:02Z",
            "tool_name": "read_file",
            "tool_input": {"Path": "SPEC.md"},
        },
        config=config,
        exporter=turn1_exporter,
    )

    # Subprocess 4: AfterTool pops inner tool frame
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterTool",
            "timestamp": "2026-12-29T22:00:03Z",
            "tool_name": "read_file",
            "tool_input": {"Path": "SPEC.md"},
            "tool_response": "# Project Specification",
            "exit_code": 0,
        },
        config=config,
        exporter=turn1_exporter,
    )

    # Subprocess 5: AfterTool pops outer tool frame
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterTool",
            "timestamp": "2026-12-29T22:00:04Z",
            "tool_name": "invoke_subagent",
            "tool_input": {"Role": "Researcher"},
            "tool_response": "Subagent finished.",
            "exit_code": 0,
        },
        config=config,
        exporter=turn1_exporter,
    )

    # Transcript lines flushed during Turn 1
    _append_jsonl(
        transcript_file,
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "content": "Summarize SPEC.md via subagent.",
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "thinking": "Delegate SPEC.md reading to Researcher subagent.",
                "content": "SPEC.md summary ready.",
                "input_tokens": 500,
                "output_tokens": 60,
            },
        ],
    )

    # Subprocess 6: AfterAgent closes Turn 1 and flushes buffered spans
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "timestamp": "2026-12-29T22:00:05Z",
            "modelName": "gemini-2.5-pro",
            "cwd": "/workspace/app",
        },
        config=config,
        exporter=turn1_exporter,
    )

    spans = turn1_exporter.get_finished_spans()
    assert len(spans) == 4
    trace_ids = {span.context.trace_id for span in spans}
    assert len(trace_ids) == 1
    turn1_trace_id = next(iter(trace_ids))

    chain_span = next(
        s
        for s in spans
        if s.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND]
        == OpenInferenceSpanKindValues.CHAIN.value
    )
    llm_span = next(
        s
        for s in spans
        if s.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND]
        == OpenInferenceSpanKindValues.LLM.value
    )
    outer_tool = next(
        s for s in spans if s.attributes.get(SpanAttributes.TOOL_NAME) == "invoke_subagent"
    )
    inner_tool = next(s for s in spans if s.attributes.get(SpanAttributes.TOOL_NAME) == "read_file")

    assert chain_span.parent is None
    assert (chain_span.end_time - chain_span.start_time) == 5_000_000_000
    assert llm_span.parent is not None
    assert llm_span.parent.span_id == chain_span.context.span_id
    assert outer_tool.parent is not None
    assert outer_tool.parent.span_id == chain_span.context.span_id
    assert (outer_tool.end_time - outer_tool.start_time) == 3_000_000_000
    assert inner_tool.parent is not None
    assert inner_tool.parent.span_id == outer_tool.context.span_id
    assert (inner_tool.end_time - inner_tool.start_time) == 1_000_000_000

    # Turn 2 on the same session_id gets a new trace_id and only reads newly appended JSONL bytes
    _append_jsonl(
        transcript_file,
        [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "thinking": "Turn 2 incremental reasoning.",
                "content": "Turn 2 complete.",
                "input_tokens": 200,
                "output_tokens": 25,
            }
        ],
    )
    turn2_exporter = InMemorySpanExporter()
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "BeforeAgent",
            "timestamp": "2026-12-29T22:01:00Z",
            "modelName": "gemini-2.5-pro",
        },
        config=config,
        exporter=turn2_exporter,
    )
    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "timestamp": "2026-12-29T22:01:02Z",
            "modelName": "gemini-2.5-pro",
        },
        config=config,
        exporter=turn2_exporter,
    )

    turn2_spans = turn2_exporter.get_finished_spans()
    assert len(turn2_spans) == 2
    turn2_trace_id = turn2_spans[0].context.trace_id
    assert turn2_trace_id != turn1_trace_id
    turn2_llm = next(
        s
        for s in turn2_spans
        if s.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND]
        == OpenInferenceSpanKindValues.LLM.value
    )
    turn2_meta = json.loads(str(turn2_llm.attributes[SpanAttributes.METADATA]))
    assert turn2_meta["thinking_traces"] == ["Turn 2 incremental reasoning."]


class _FailingExporter(SpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        _ = spans
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        pass


def test_offline_exporter_retains_buffered_spans_until_flushed_then_auto_prunes(
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "brain"
    session_id = "sess-offline"
    _append_jsonl(
        transcript_dir / session_id / "transcript_full.jsonl",
        [
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "thinking": "Buffered while Phoenix offline.",
                "content": "Done.",
                "input_tokens": 40,
                "output_tokens": 10,
            }
        ],
    )
    config = ObservabilityConfig(
        transcript_dir=transcript_dir,
        state_dir=tmp_path / "state",
    )

    outcome = handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "modelName": "gemini-2.5-flash",
        },
        config=config,
        exporter=_FailingExporter(),
    )
    assert outcome.buffered_spans == 2
    assert outcome.flushed_spans == 0

    online_exporter = InMemorySpanExporter()
    flushed = flush_pending_spans(config=config, exporter=online_exporter)
    assert flushed == 2
    assert len(online_exporter.get_finished_spans()) == 2

    # Second flush exports nothing because rows were pruned on confirmed export
    second_exporter = InMemorySpanExporter()
    assert flush_pending_spans(config=config, exporter=second_exporter) == 0
    assert second_exporter.get_finished_spans() == ()


def test_prune_stale_records_keeps_fresh_spans_and_removes_expired_spans(
    tmp_path: Path,
) -> None:
    transcript_dir = tmp_path / "brain"
    session_id = "sess-prune"
    _append_jsonl(
        transcript_dir / session_id / "transcript_full.jsonl",
        [
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "thinking": "Will expire after retention window.",
                "content": "Old turn.",
                "input_tokens": 20,
                "output_tokens": 5,
            }
        ],
    )
    config = ObservabilityConfig(
        transcript_dir=transcript_dir,
        state_dir=tmp_path / "state",
    )

    handle_lifecycle_hook(
        {
            "session_id": session_id,
            "hook_event_name": "AfterAgent",
            "modelName": "gemini-2.5-flash",
        },
        config=config,
        exporter=_FailingExporter(),
    )

    with pytest.raises(ValueError, match="days"):
        prune_stale_records(config=config, days=-1)

    # Fresh records within 7-day retention window are preserved
    assert prune_stale_records(config=config, days=7) == 0

    # Advancing clock 8 days past creation prunes the stale unexported spans
    future_now = time.time() + (8 * 86400)
    pruned = prune_stale_records(config=config, days=7, now=future_now)
    assert pruned >= 2

    exporter = InMemorySpanExporter()
    assert flush_pending_spans(config=config, exporter=exporter) == 0
