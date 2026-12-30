"""SQLite-backed trace context propagation and transient OpenInference span buffer."""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openinference.semconv.resource import ResourceAttributes
from openinference.semconv.trace import (
    MessageAttributes,
    OpenInferenceSpanKindValues,
    SpanAttributes,
)
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import IdGenerator, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import NonRecordingSpan, SpanContext, Status, StatusCode, TraceFlags

from agent_obs.config import ObservabilityConfig
from agent_obs.ingestion import (
    IngestionError,
    MergedEvent,
    ToolCallRecord,
    ingest_hook_event,
)
from agent_obs.telemetry import create_otlp_exporter

TURN_START_EVENTS = frozenset({"BeforeAgent", "BeforeTurn"})
TURN_END_EVENTS = frozenset({"AfterAgent", "AfterTurn"})
TOOL_START_EVENTS = frozenset({"BeforeTool", "BeforeSubagent"})
TOOL_END_EVENTS = frozenset({"AfterTool", "AfterSubagent"})


@dataclass(frozen=True, slots=True)
class HookProcessResult:
    """Summary returned after processing one lifecycle hook subprocess."""

    session_id: str
    event_kind: str
    trace_id: str
    byte_offset: int
    buffered_spans: int
    flushed_spans: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": "allow",
            "session_id": self.session_id,
            "event_kind": self.event_kind,
            "trace_id": self.trace_id,
            "byte_offset": self.byte_offset,
            "buffered_spans": self.buffered_spans,
            "flushed_spans": self.flushed_spans,
        }


class _FixedIdGenerator(IdGenerator):
    def __init__(self, trace_id: int, span_id: int) -> None:
        self._trace_id = trace_id
        self._span_id = span_id

    def generate_trace_id(self) -> int:
        return self._trace_id

    def generate_span_id(self) -> int:
        return self._span_id


def _new_trace_id_hex() -> str:
    val = 0
    while val == 0:
        val = int.from_bytes(secrets.token_bytes(16), "big")
    return f"{val:032x}"


def _new_span_id_hex() -> str:
    val = 0
    while val == 0:
        val = int.from_bytes(secrets.token_bytes(8), "big")
    return f"{val:016x}"


def _parse_timestamp_ns(raw_ts: Any) -> int:
    if isinstance(raw_ts, str) and raw_ts.strip():
        normalized = raw_ts.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(normalized)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return int(parsed.timestamp() * 1_000_000_000)
        except ValueError:
            pass
    return time.time_ns()


def _parse_raw_hook(raw_payload: str | bytes | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(raw_payload, Mapping):
        return dict(raw_payload)
    text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else raw_payload
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestionError(f"Invalid hook JSON payload: {exc.msg}") from exc
    if not isinstance(parsed, Mapping):
        raise IngestionError("Hook JSON payload must be a JSON object.")
    return dict(parsed)


def _connect_db(sqlite_path: Path) -> sqlite3.Connection:
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(sqlite_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS session_contexts (
            session_id TEXT PRIMARY KEY,
            byte_offset INTEGER NOT NULL DEFAULT 0,
            trace_id TEXT,
            root_span_id TEXT,
            turn_start_ns INTEGER,
            parent_stack_json TEXT NOT NULL DEFAULT '[]',
            tool_spans_emitted INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS buffered_spans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            trace_id TEXT NOT NULL,
            span_id TEXT NOT NULL,
            parent_span_id TEXT,
            name TEXT NOT NULL,
            start_ns INTEGER NOT NULL,
            end_ns INTEGER NOT NULL,
            status_code TEXT NOT NULL,
            status_description TEXT,
            attributes_json TEXT NOT NULL,
            project_name TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        """
    )
    return conn


def _build_llm_attributes(event: MergedEvent) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        SpanAttributes.OPENINFERENCE_SPAN_KIND: OpenInferenceSpanKindValues.LLM.value,
        SpanAttributes.SESSION_ID: event.session_id,
        SpanAttributes.LLM_TOKEN_COUNT_PROMPT: event.input_tokens,
        SpanAttributes.LLM_TOKEN_COUNT_COMPLETION: event.output_tokens,
        SpanAttributes.LLM_TOKEN_COUNT_TOTAL: event.input_tokens + event.output_tokens,
    }
    if event.model_name:
        attrs[SpanAttributes.LLM_MODEL_NAME] = event.model_name
    if event.cache_read_tokens > 0:
        attrs[SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ] = event.cache_read_tokens
    if event.user_inputs:
        attrs[SpanAttributes.INPUT_VALUE] = "\n\n".join(event.user_inputs)
        for idx, text in enumerate(event.user_inputs):
            prefix = f"{SpanAttributes.LLM_INPUT_MESSAGES}.{idx}"
            attrs[f"{prefix}.{MessageAttributes.MESSAGE_ROLE}"] = "user"
            attrs[f"{prefix}.{MessageAttributes.MESSAGE_CONTENT}"] = text
    if event.model_outputs:
        attrs[SpanAttributes.OUTPUT_VALUE] = "\n\n".join(event.model_outputs)
        for idx, text in enumerate(event.model_outputs):
            prefix = f"{SpanAttributes.LLM_OUTPUT_MESSAGES}.{idx}"
            attrs[f"{prefix}.{MessageAttributes.MESSAGE_ROLE}"] = "assistant"
            attrs[f"{prefix}.{MessageAttributes.MESSAGE_CONTENT}"] = text
    if event.thinking_traces:
        attrs[SpanAttributes.METADATA] = json.dumps(
            {"thinking_traces": list(event.thinking_traces)}
        )
    return attrs


def _build_tool_attributes(session_id: str, tool: ToolCallRecord) -> dict[str, Any]:
    params_json = json.dumps(tool.arguments)
    attrs: dict[str, Any] = {
        SpanAttributes.OPENINFERENCE_SPAN_KIND: OpenInferenceSpanKindValues.TOOL.value,
        SpanAttributes.SESSION_ID: session_id,
        SpanAttributes.TOOL_NAME: tool.name,
        SpanAttributes.TOOL_PARAMETERS: params_json,
        SpanAttributes.INPUT_VALUE: params_json,
    }
    if tool.output is not None:
        attrs[SpanAttributes.OUTPUT_VALUE] = tool.output
    return attrs


def _build_chain_attributes(event: MergedEvent) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        SpanAttributes.OPENINFERENCE_SPAN_KIND: OpenInferenceSpanKindValues.CHAIN.value,
        SpanAttributes.SESSION_ID: event.session_id,
    }
    if event.user_inputs:
        attrs[SpanAttributes.INPUT_VALUE] = "\n\n".join(event.user_inputs)
    if event.model_outputs:
        attrs[SpanAttributes.OUTPUT_VALUE] = "\n\n".join(event.model_outputs)
    meta: dict[str, Any] = {"event_kind": event.event_kind}
    if event.workspace:
        meta["workspace"] = event.workspace
    if event.timestamp:
        meta["timestamp"] = event.timestamp
    attrs[SpanAttributes.METADATA] = json.dumps(meta)
    return attrs


def _enqueue_span(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    trace_id: str,
    span_id: str,
    parent_span_id: str | None,
    name: str,
    start_ns: int,
    end_ns: int,
    status_code: str,
    status_description: str | None,
    attributes: Mapping[str, Any],
    project_name: str,
    created_at: float | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO buffered_spans (
            session_id, trace_id, span_id, parent_span_id, name,
            start_ns, end_ns, status_code, status_description,
            attributes_json, project_name, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            trace_id,
            span_id,
            parent_span_id,
            name,
            start_ns,
            max(end_ns, start_ns),
            status_code,
            status_description,
            json.dumps(dict(attributes)),
            project_name,
            time.time() if created_at is None else created_at,
        ),
    )


def _reconstruct_readable_span(row: sqlite3.Row) -> ReadableSpan:
    trace_int = int(str(row["trace_id"]), 16)
    span_int = int(str(row["span_id"]), 16)
    parent_hex = row["parent_span_id"]
    project_name = str(row["project_name"])

    collector = InMemorySpanExporter()
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": project_name,
                ResourceAttributes.PROJECT_NAME: project_name,
            }
        ),
        id_generator=_FixedIdGenerator(trace_int, span_int),
    )
    provider.add_span_processor(SimpleSpanProcessor(collector))
    tracer = provider.get_tracer("agent_obs")

    parent_ctx: trace.Context | None = None
    if isinstance(parent_hex, str) and parent_hex:
        parent_span_ctx = SpanContext(
            trace_id=trace_int,
            span_id=int(parent_hex, 16),
            is_remote=True,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
        )
        parent_ctx = trace.set_span_in_context(NonRecordingSpan(parent_span_ctx))

    span = tracer.start_span(
        str(row["name"]),
        context=parent_ctx,
        start_time=int(row["start_ns"]),
    )
    attributes: dict[str, Any] = json.loads(str(row["attributes_json"]))
    for key, value in attributes.items():
        span.set_attribute(key, value)

    if str(row["status_code"]) == "ERROR":
        desc = row["status_description"]
        span.set_status(Status(StatusCode.ERROR, description=str(desc) if desc else None))
    else:
        span.set_status(Status(StatusCode.OK))

    span.end(end_time=int(row["end_ns"]))
    provider.force_flush()
    provider.shutdown()
    return collector.get_finished_spans()[0]


def flush_pending_spans(
    *,
    config: ObservabilityConfig,
    exporter: SpanExporter | None = None,
) -> int:
    """Export queued spans from buffer.db and prune rows upon confirmed OTLP export."""
    conn = _connect_db(config.sqlite_path)
    try:
        rows = conn.execute("SELECT * FROM buffered_spans ORDER BY id ASC").fetchall()
        if not rows:
            return 0

        spans = [_reconstruct_readable_span(row) for row in rows]
        active_exporter = create_otlp_exporter(config) if exporter is None else exporter
        owns_exporter = exporter is None
        try:
            result = active_exporter.export(spans)
        except Exception:
            return 0
        finally:
            if owns_exporter:
                active_exporter.shutdown()

        if result != SpanExportResult.SUCCESS:
            return 0

        ids = [int(row["id"]) for row in rows]
        placeholders = ",".join("?" for _ in ids)
        with conn:
            conn.execute(f"DELETE FROM buffered_spans WHERE id IN ({placeholders})", ids)
        return len(ids)
    finally:
        conn.close()


def prune_stale_records(
    *,
    config: ObservabilityConfig,
    days: int,
    now: float | None = None,
) -> int:
    """Prune unexported buffered spans and inactive session rows older than N days."""
    if days < 0:
        raise ValueError("Retention window 'days' must be non-negative.")

    reference_time = time.time() if now is None else now
    cutoff = reference_time - (days * 86400)
    conn = _connect_db(config.sqlite_path)
    try:
        with conn:
            span_cur = conn.execute(
                "DELETE FROM buffered_spans WHERE created_at <= ?",
                (cutoff,),
            )
            sess_cur = conn.execute(
                "DELETE FROM session_contexts WHERE trace_id IS NULL AND updated_at <= ?",
                (cutoff,),
            )
            return int(span_cur.rowcount) + int(sess_cur.rowcount)
    finally:
        conn.close()


def handle_lifecycle_hook(
    raw_payload: str | bytes | Mapping[str, Any],
    *,
    config: ObservabilityConfig,
    exporter: SpanExporter | None = None,
) -> HookProcessResult:
    """Process one ephemeral lifecycle hook subprocess using SQLite state & span buffer."""
    payload = _parse_raw_hook(raw_payload)
    session_id = str(payload.get("session_id") or payload.get("conversation_id") or "").strip()
    if not session_id:
        raise IngestionError("Hook payload missing required 'session_id'.")
    event_kind = str(
        payload.get("hook_event_name") or payload.get("event_name") or payload.get("event") or ""
    ).strip()
    if not event_kind:
        raise IngestionError("Hook payload missing required 'hook_event_name'.")

    ts_ns = _parse_timestamp_ns(payload.get("timestamp"))
    now_epoch = time.time()

    conn = _connect_db(config.sqlite_path)
    buffered_added = 0
    try:
        row = conn.execute(
            "SELECT * FROM session_contexts WHERE session_id = ?",
            (session_id,),
        ).fetchone()

        byte_offset = int(row["byte_offset"]) if row else 0
        trace_id = str(row["trace_id"]) if row and row["trace_id"] else ""
        root_span_id = str(row["root_span_id"]) if row and row["root_span_id"] else ""
        turn_start_ns = (
            int(row["turn_start_ns"]) if row and row["turn_start_ns"] is not None else ts_ns
        )
        parent_stack: list[dict[str, Any]] = (
            json.loads(str(row["parent_stack_json"])) if row else []
        )
        tool_spans_emitted = int(row["tool_spans_emitted"]) if row else 0

        if event_kind in TURN_START_EVENTS or not trace_id or not root_span_id:
            trace_id = _new_trace_id_hex()
            root_span_id = _new_span_id_hex()
            turn_start_ns = ts_ns
            parent_stack = []
            tool_spans_emitted = 0

        if event_kind in TOOL_START_EVENTS:
            tool_name = str(payload.get("tool_name") or "tool").strip()
            parent_id = str(parent_stack[-1]["span_id"]) if parent_stack else root_span_id
            parent_stack.append(
                {
                    "span_id": _new_span_id_hex(),
                    "parent_span_id": parent_id,
                    "tool_name": tool_name,
                    "start_ns": ts_ns,
                }
            )
            with conn:
                conn.execute(
                    """
                    INSERT INTO session_contexts (
                        session_id, byte_offset, trace_id, root_span_id,
                        turn_start_ns, parent_stack_json, tool_spans_emitted, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        trace_id = excluded.trace_id,
                        root_span_id = excluded.root_span_id,
                        turn_start_ns = excluded.turn_start_ns,
                        parent_stack_json = excluded.parent_stack_json,
                        tool_spans_emitted = excluded.tool_spans_emitted,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session_id,
                        byte_offset,
                        trace_id,
                        root_span_id,
                        turn_start_ns,
                        json.dumps(parent_stack),
                        tool_spans_emitted,
                        now_epoch,
                    ),
                )
            return HookProcessResult(
                session_id=session_id,
                event_kind=event_kind,
                trace_id=trace_id,
                byte_offset=byte_offset,
                buffered_spans=0,
                flushed_spans=0,
            )

        if event_kind in TURN_START_EVENTS:
            with conn:
                conn.execute(
                    """
                    INSERT INTO session_contexts (
                        session_id, byte_offset, trace_id, root_span_id,
                        turn_start_ns, parent_stack_json, tool_spans_emitted, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        trace_id = excluded.trace_id,
                        root_span_id = excluded.root_span_id,
                        turn_start_ns = excluded.turn_start_ns,
                        parent_stack_json = excluded.parent_stack_json,
                        tool_spans_emitted = excluded.tool_spans_emitted,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session_id,
                        byte_offset,
                        trace_id,
                        root_span_id,
                        turn_start_ns,
                        "[]",
                        0,
                        now_epoch,
                    ),
                )
            return HookProcessResult(
                session_id=session_id,
                event_kind=event_kind,
                trace_id=trace_id,
                byte_offset=byte_offset,
                buffered_spans=0,
                flushed_spans=0,
            )

        if event_kind in TOOL_END_EVENTS:
            tool_name = str(payload.get("tool_name") or "tool").strip()
            matched_idx: int | None = None
            for idx in range(len(parent_stack) - 1, -1, -1):
                if parent_stack[idx].get("tool_name") == tool_name:
                    matched_idx = idx
                    break
            if matched_idx is not None:
                frame = parent_stack.pop(matched_idx)
                tool_span_id = str(frame["span_id"])
                parent_id = str(frame["parent_span_id"])
                start_ns = int(frame["start_ns"])
            else:
                tool_span_id = _new_span_id_hex()
                parent_id = str(parent_stack[-1]["span_id"]) if parent_stack else root_span_id
                start_ns = ts_ns

            raw_input = payload.get("tool_input")
            norm_input = dict(raw_input) if isinstance(raw_input, Mapping) else {}
            raw_resp = payload.get("tool_response")
            if isinstance(raw_resp, str):
                norm_output: str | None = raw_resp
            elif raw_resp is not None:
                norm_output = json.dumps(raw_resp)
            else:
                norm_output = None
            raw_exit = payload.get("exit_code")
            exit_code = int(raw_exit) if isinstance(raw_exit, int) else None

            tool_record = ToolCallRecord(
                name=tool_name,
                arguments=norm_input,
                output=norm_output,
                exit_code=exit_code,
            )
            is_err = exit_code not in (None, 0)
            with conn:
                _enqueue_span(
                    conn,
                    session_id=session_id,
                    trace_id=trace_id,
                    span_id=tool_span_id,
                    parent_span_id=parent_id,
                    name=f"tool.{tool_name}",
                    start_ns=start_ns,
                    end_ns=ts_ns,
                    status_code="ERROR" if is_err else "OK",
                    status_description=f"exit_code={exit_code}" if is_err else None,
                    attributes=_build_tool_attributes(session_id, tool_record),
                    project_name=config.phoenix_project_name,
                )
                buffered_added += 1
                tool_spans_emitted += 1
                conn.execute(
                    """
                    INSERT INTO session_contexts (
                        session_id, byte_offset, trace_id, root_span_id,
                        turn_start_ns, parent_stack_json, tool_spans_emitted, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        trace_id = excluded.trace_id,
                        root_span_id = excluded.root_span_id,
                        turn_start_ns = excluded.turn_start_ns,
                        parent_stack_json = excluded.parent_stack_json,
                        tool_spans_emitted = excluded.tool_spans_emitted,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session_id,
                        byte_offset,
                        trace_id,
                        root_span_id,
                        turn_start_ns,
                        json.dumps(parent_stack),
                        tool_spans_emitted,
                        now_epoch,
                    ),
                )
            return HookProcessResult(
                session_id=session_id,
                event_kind=event_kind,
                trace_id=trace_id,
                byte_offset=byte_offset,
                buffered_spans=buffered_added,
                flushed_spans=0,
            )

        # Turn completion (AfterAgent / AfterTurn) or intermediate model hook
        ingestion = ingest_hook_event(payload, config=config, byte_offset=byte_offset)
        event = ingestion.event
        next_offset = ingestion.next_offset
        has_llm = bool(
            event.thinking_traces
            or event.model_outputs
            or event.input_tokens > 0
            or event.output_tokens > 0
        )
        active_parent = str(parent_stack[-1]["span_id"]) if parent_stack else root_span_id

        with conn:
            if has_llm:
                _enqueue_span(
                    conn,
                    session_id=session_id,
                    trace_id=trace_id,
                    span_id=_new_span_id_hex(),
                    parent_span_id=active_parent,
                    name=event.model_name or "llm.generate",
                    start_ns=turn_start_ns,
                    end_ns=ts_ns,
                    status_code="OK",
                    status_description=None,
                    attributes=_build_llm_attributes(event),
                    project_name=config.phoenix_project_name,
                )
                buffered_added += 1

            if tool_spans_emitted == 0:
                for tool in event.tool_calls:
                    is_err = tool.exit_code not in (None, 0)
                    _enqueue_span(
                        conn,
                        session_id=session_id,
                        trace_id=trace_id,
                        span_id=_new_span_id_hex(),
                        parent_span_id=root_span_id,
                        name=f"tool.{tool.name}",
                        start_ns=turn_start_ns,
                        end_ns=ts_ns,
                        status_code="ERROR" if is_err else "OK",
                        status_description=f"exit_code={tool.exit_code}" if is_err else None,
                        attributes=_build_tool_attributes(session_id, tool),
                        project_name=config.phoenix_project_name,
                    )
                    buffered_added += 1

            if event_kind in TURN_END_EVENTS:
                _enqueue_span(
                    conn,
                    session_id=session_id,
                    trace_id=trace_id,
                    span_id=root_span_id,
                    parent_span_id=None,
                    name=f"agent.turn.{event_kind}",
                    start_ns=turn_start_ns,
                    end_ns=ts_ns,
                    status_code="OK",
                    status_description=None,
                    attributes=_build_chain_attributes(event),
                    project_name=config.phoenix_project_name,
                )
                buffered_added += 1
                conn.execute(
                    """
                    INSERT INTO session_contexts (
                        session_id, byte_offset, trace_id, root_span_id,
                        turn_start_ns, parent_stack_json, tool_spans_emitted, updated_at
                    ) VALUES (?, ?, NULL, NULL, NULL, '[]', 0, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        byte_offset = excluded.byte_offset,
                        trace_id = NULL,
                        root_span_id = NULL,
                        turn_start_ns = NULL,
                        parent_stack_json = '[]',
                        tool_spans_emitted = 0,
                        updated_at = excluded.updated_at
                    """,
                    (session_id, next_offset, now_epoch),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO session_contexts (
                        session_id, byte_offset, trace_id, root_span_id,
                        turn_start_ns, parent_stack_json, tool_spans_emitted, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        byte_offset = excluded.byte_offset,
                        trace_id = excluded.trace_id,
                        root_span_id = excluded.root_span_id,
                        turn_start_ns = excluded.turn_start_ns,
                        parent_stack_json = excluded.parent_stack_json,
                        tool_spans_emitted = excluded.tool_spans_emitted,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session_id,
                        next_offset,
                        trace_id,
                        root_span_id,
                        turn_start_ns,
                        json.dumps(parent_stack),
                        tool_spans_emitted,
                        now_epoch,
                    ),
                )
    finally:
        conn.close()

    flushed = 0
    if event_kind in TURN_END_EVENTS:
        flushed = flush_pending_spans(config=config, exporter=exporter)

    return HookProcessResult(
        session_id=session_id,
        event_kind=event_kind,
        trace_id=trace_id,
        byte_offset=next_offset,
        buffered_spans=buffered_added,
        flushed_spans=flushed,
    )
