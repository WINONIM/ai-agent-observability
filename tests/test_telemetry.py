import json
from pathlib import Path

import requests
from openinference.semconv.resource import ResourceAttributes
from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from requests.adapters import BaseAdapter

from agent_obs.config import ObservabilityConfig
from agent_obs.ingestion import MergedEvent, ToolCallRecord
from agent_obs.telemetry import create_otlp_exporter, export_merged_event


def test_exports_parent_child_openinference_chain_llm_and_tool_spans(tmp_path: Path) -> None:
    config = ObservabilityConfig(
        state_dir=tmp_path / "state",
        phoenix_project_name="agent-debug-proj",
    )
    event = MergedEvent(
        session_id="sess-42",
        event_kind="AfterAgent",
        timestamp="2026-12-29T21:00:00Z",
        model_name="gemini-2.5-pro",
        workspace="/workspace/demo",
        user_inputs=("Run pytest and summarize results.",),
        thinking_traces=("First run pytest, then report.",),
        model_outputs=("All tests passed.",),
        tool_calls=(
            ToolCallRecord(
                name="run_command",
                arguments={"CommandLine": "pytest"},
                output="20 passed",
                exit_code=0,
            ),
            ToolCallRecord(
                name="read_file",
                arguments={"Path": "missing.txt"},
                output="File not found",
                exit_code=1,
            ),
        ),
        input_tokens=1200,
        cache_read_tokens=400,
        output_tokens=150,
    )
    exporter = InMemorySpanExporter()

    export_merged_event(event, config=config, exporter=exporter)

    spans = exporter.get_finished_spans()
    by_kind: dict[str, list] = {}
    for span in spans:
        assert span.resource.attributes[ResourceAttributes.PROJECT_NAME] == "agent-debug-proj"
        kind = str(span.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND])
        by_kind.setdefault(kind, []).append(span)

    assert len(by_kind[OpenInferenceSpanKindValues.CHAIN.value]) == 1
    assert len(by_kind[OpenInferenceSpanKindValues.LLM.value]) == 1
    assert len(by_kind[OpenInferenceSpanKindValues.TOOL.value]) == 2

    chain_span = by_kind[OpenInferenceSpanKindValues.CHAIN.value][0]
    llm_span = by_kind[OpenInferenceSpanKindValues.LLM.value][0]
    tool_spans = by_kind[OpenInferenceSpanKindValues.TOOL.value]

    assert chain_span.parent is None
    assert chain_span.attributes[SpanAttributes.SESSION_ID] == "sess-42"
    assert chain_span.attributes[SpanAttributes.INPUT_VALUE] == "Run pytest and summarize results."
    assert chain_span.attributes[SpanAttributes.OUTPUT_VALUE] == "All tests passed."
    chain_meta = json.loads(str(chain_span.attributes[SpanAttributes.METADATA]))
    assert chain_meta["workspace"] == "/workspace/demo"

    assert llm_span.context.trace_id == chain_span.context.trace_id
    assert llm_span.parent is not None
    assert llm_span.parent.span_id == chain_span.context.span_id
    assert llm_span.attributes[SpanAttributes.LLM_MODEL_NAME] == "gemini-2.5-pro"
    assert llm_span.attributes[SpanAttributes.LLM_TOKEN_COUNT_PROMPT] == 1200
    assert llm_span.attributes[SpanAttributes.LLM_TOKEN_COUNT_COMPLETION] == 150
    assert llm_span.attributes[SpanAttributes.LLM_TOKEN_COUNT_TOTAL] == 1350
    assert llm_span.attributes[SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ] == 400
    assert (
        llm_span.attributes["llm.input_messages.0.message.content"]
        == "Run pytest and summarize results."
    )
    assert llm_span.attributes["llm.output_messages.0.message.content"] == "All tests passed."
    llm_meta = json.loads(str(llm_span.attributes[SpanAttributes.METADATA]))
    assert llm_meta["thinking_traces"] == ["First run pytest, then report."]

    ok_tool = next(s for s in tool_spans if s.attributes[SpanAttributes.TOOL_NAME] == "run_command")
    failed_tool = next(
        s for s in tool_spans if s.attributes[SpanAttributes.TOOL_NAME] == "read_file"
    )

    assert ok_tool.context.trace_id == chain_span.context.trace_id
    assert ok_tool.parent is not None
    assert ok_tool.parent.span_id == chain_span.context.span_id
    assert json.loads(str(ok_tool.attributes[SpanAttributes.TOOL_PARAMETERS])) == {
        "CommandLine": "pytest"
    }
    assert ok_tool.attributes[SpanAttributes.OUTPUT_VALUE] == "20 passed"
    assert ok_tool.status.status_code == StatusCode.OK

    assert failed_tool.parent is not None
    assert failed_tool.parent.span_id == chain_span.context.span_id
    assert failed_tool.status.status_code == StatusCode.ERROR


def test_tool_only_hook_event_does_not_emit_empty_llm_span(tmp_path: Path) -> None:
    config = ObservabilityConfig(state_dir=tmp_path / "state")
    tool_only_event = MergedEvent(
        session_id="sess-tool",
        event_kind="AfterTool",
        timestamp="2026-12-29T21:05:00Z",
        model_name="gemini-2.5-flash",
        workspace="/workspace/demo",
        user_inputs=(),
        thinking_traces=(),
        model_outputs=(),
        tool_calls=(
            ToolCallRecord(
                name="run_command",
                arguments={"CommandLine": "ls"},
                output="README.md",
                exit_code=0,
            ),
        ),
        input_tokens=0,
        cache_read_tokens=0,
        output_tokens=0,
    )
    exporter = InMemorySpanExporter()

    export_merged_event(tool_only_event, config=config, exporter=exporter)

    kinds = [
        str(span.attributes[SpanAttributes.OPENINFERENCE_SPAN_KIND])
        for span in exporter.get_finished_spans()
    ]
    assert OpenInferenceSpanKindValues.LLM.value not in kinds
    assert kinds.count(OpenInferenceSpanKindValues.CHAIN.value) == 1
    assert kinds.count(OpenInferenceSpanKindValues.TOOL.value) == 1


class _RecordingHTTPAdapter(BaseAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[requests.PreparedRequest] = []

    def send(  # type: ignore[override]
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: float | tuple[float, float] | None = None,
        verify: bool | str = True,
        cert: str | tuple[str, str] | None = None,
        proxies: dict[str, str] | None = None,
    ) -> requests.Response:
        _ = (stream, timeout, verify, cert, proxies)
        self.requests.append(request)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b""
        resp.request = request
        return resp

    def close(self) -> None:
        pass


def test_otlp_exporter_normalizes_base_endpoint_and_sends_auth_and_protobuf(
    tmp_path: Path,
) -> None:
    config = ObservabilityConfig.from_env(
        {
            "HOME": str(tmp_path / "home"),
            "PHOENIX_COLLECTOR_ENDPOINT": "http://phoenix.local:6006/",
            "PHOENIX_PROJECT_NAME": "wire-test-proj",
            "PHOENIX_API_KEY": "test-token-123",
        },
        cwd=tmp_path,
    )
    adapter = _RecordingHTTPAdapter()
    http_session = requests.Session()
    http_session.mount("http://", adapter)

    event = MergedEvent(
        session_id="sess-wire",
        event_kind="AfterAgent",
        timestamp="2026-12-29T21:10:00Z",
        model_name="gemini-2.5-pro",
        workspace="/workspace/wire",
        user_inputs=("Hello",),
        thinking_traces=("Thinking...",),
        model_outputs=("Hi!",),
        tool_calls=(),
        input_tokens=10,
        cache_read_tokens=0,
        output_tokens=5,
    )

    exporter = create_otlp_exporter(config, session=http_session)
    export_merged_event(event, config=config, exporter=exporter)

    assert len(adapter.requests) == 1
    sent = adapter.requests[0]
    assert sent.url == "http://phoenix.local:6006/v1/traces"
    assert sent.headers.get("authorization") == "Bearer test-token-123"
    assert sent.headers.get("Content-Type") == "application/x-protobuf"
    assert isinstance(sent.body, bytes)

    otlp_req = ExportTraceServiceRequest()
    otlp_req.ParseFromString(sent.body)
    assert len(otlp_req.resource_spans) == 1
    exported_spans = otlp_req.resource_spans[0].scope_spans[0].spans
    assert len(exported_spans) == 2
