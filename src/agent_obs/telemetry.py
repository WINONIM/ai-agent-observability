"""OpenInference span mapper and OTLP/HTTP exporter for Arize Phoenix."""

from __future__ import annotations

import json
from typing import Any

import requests
from openinference.semconv.resource import ResourceAttributes
from openinference.semconv.trace import (
    MessageAttributes,
    OpenInferenceSpanKindValues,
    SpanAttributes,
)
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from agent_obs.config import ObservabilityConfig
from agent_obs.ingestion import MergedEvent, ToolCallRecord


def _normalize_otlp_traces_endpoint(endpoint: str) -> str:
    trimmed = endpoint.strip().rstrip("/")
    if not trimmed.endswith("/v1/traces"):
        return f"{trimmed}/v1/traces"
    return trimmed


def create_otlp_exporter(
    config: ObservabilityConfig,
    *,
    session: requests.Session | None = None,
    timeout: float = 1.5,
) -> OTLPSpanExporter:
    """Create an OTLP/HTTP span exporter configured from ObservabilityConfig."""
    headers: dict[str, str] | None = None
    if config.phoenix_api_key:
        headers = {"authorization": f"Bearer {config.phoenix_api_key}"}
    return OTLPSpanExporter(
        endpoint=_normalize_otlp_traces_endpoint(config.phoenix_endpoint),
        headers=headers,
        session=session,
        timeout=timeout,
    )


def _has_llm_activity(event: MergedEvent) -> bool:
    return bool(
        event.thinking_traces
        or event.model_outputs
        or event.input_tokens > 0
        or event.output_tokens > 0
    )


def _emit_llm_span(tracer: trace.Tracer, event: MergedEvent, parent_ctx: trace.Context) -> None:
    span_name = event.model_name or "llm.generate"
    with tracer.start_as_current_span(span_name, context=parent_ctx) as llm_span:
        llm_span.set_attribute(
            SpanAttributes.OPENINFERENCE_SPAN_KIND,
            OpenInferenceSpanKindValues.LLM.value,
        )
        llm_span.set_attribute(SpanAttributes.SESSION_ID, event.session_id)
        if event.model_name:
            llm_span.set_attribute(SpanAttributes.LLM_MODEL_NAME, event.model_name)

        if event.user_inputs:
            llm_span.set_attribute(SpanAttributes.INPUT_VALUE, "\n\n".join(event.user_inputs))
            for idx, text in enumerate(event.user_inputs):
                prefix = f"{SpanAttributes.LLM_INPUT_MESSAGES}.{idx}"
                llm_span.set_attribute(f"{prefix}.{MessageAttributes.MESSAGE_ROLE}", "user")
                llm_span.set_attribute(f"{prefix}.{MessageAttributes.MESSAGE_CONTENT}", text)

        if event.model_outputs:
            llm_span.set_attribute(SpanAttributes.OUTPUT_VALUE, "\n\n".join(event.model_outputs))
            for idx, text in enumerate(event.model_outputs):
                prefix = f"{SpanAttributes.LLM_OUTPUT_MESSAGES}.{idx}"
                llm_span.set_attribute(f"{prefix}.{MessageAttributes.MESSAGE_ROLE}", "assistant")
                llm_span.set_attribute(f"{prefix}.{MessageAttributes.MESSAGE_CONTENT}", text)

        llm_span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_PROMPT, event.input_tokens)
        llm_span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_COMPLETION, event.output_tokens)
        llm_span.set_attribute(
            SpanAttributes.LLM_TOKEN_COUNT_TOTAL,
            event.input_tokens + event.output_tokens,
        )
        if event.cache_read_tokens > 0:
            llm_span.set_attribute(
                SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ,
                event.cache_read_tokens,
            )

        if event.thinking_traces:
            llm_span.set_attribute(
                SpanAttributes.METADATA,
                json.dumps({"thinking_traces": list(event.thinking_traces)}),
            )
        llm_span.set_status(Status(StatusCode.OK))


def _emit_tool_span(
    tracer: trace.Tracer,
    session_id: str,
    tool: ToolCallRecord,
    parent_ctx: trace.Context,
) -> None:
    params_json = json.dumps(tool.arguments)
    with tracer.start_as_current_span(f"tool.{tool.name}", context=parent_ctx) as tool_span:
        tool_span.set_attribute(
            SpanAttributes.OPENINFERENCE_SPAN_KIND,
            OpenInferenceSpanKindValues.TOOL.value,
        )
        tool_span.set_attribute(SpanAttributes.SESSION_ID, session_id)
        tool_span.set_attribute(SpanAttributes.TOOL_NAME, tool.name)
        tool_span.set_attribute(SpanAttributes.TOOL_PARAMETERS, params_json)
        tool_span.set_attribute(SpanAttributes.INPUT_VALUE, params_json)
        if tool.output is not None:
            tool_span.set_attribute(SpanAttributes.OUTPUT_VALUE, tool.output)

        if tool.exit_code not in (None, 0):
            tool_span.set_status(
                Status(StatusCode.ERROR, description=f"exit_code={tool.exit_code}")
            )
        else:
            tool_span.set_status(Status(StatusCode.OK))


def export_merged_event(
    event: MergedEvent,
    *,
    config: ObservabilityConfig,
    exporter: SpanExporter | None = None,
) -> None:
    """Emit OpenInference CHAIN, LLM, and TOOL spans for a MergedEvent and flush."""
    active_exporter = create_otlp_exporter(config) if exporter is None else exporter
    owns_exporter = exporter is None
    batch_collector = InMemorySpanExporter()
    resource = Resource.create(
        {
            "service.name": config.phoenix_project_name,
            ResourceAttributes.PROJECT_NAME: config.phoenix_project_name,
        }
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(SimpleSpanProcessor(batch_collector))
    tracer = provider.get_tracer("agent_obs")

    try:
        with tracer.start_as_current_span(f"agent.turn.{event.event_kind}") as chain_span:
            chain_span.set_attribute(
                SpanAttributes.OPENINFERENCE_SPAN_KIND,
                OpenInferenceSpanKindValues.CHAIN.value,
            )
            chain_span.set_attribute(SpanAttributes.SESSION_ID, event.session_id)
            if event.user_inputs:
                chain_span.set_attribute(SpanAttributes.INPUT_VALUE, "\n\n".join(event.user_inputs))
            if event.model_outputs:
                chain_span.set_attribute(
                    SpanAttributes.OUTPUT_VALUE, "\n\n".join(event.model_outputs)
                )

            chain_meta: dict[str, Any] = {"event_kind": event.event_kind}
            if event.workspace:
                chain_meta["workspace"] = event.workspace
            if event.timestamp:
                chain_meta["timestamp"] = event.timestamp
            chain_span.set_attribute(SpanAttributes.METADATA, json.dumps(chain_meta))

            parent_ctx = trace.set_span_in_context(chain_span)
            if _has_llm_activity(event):
                _emit_llm_span(tracer, event, parent_ctx)
            for tool in event.tool_calls:
                _emit_tool_span(tracer, event.session_id, tool, parent_ctx)

            chain_span.set_status(Status(StatusCode.OK))
    finally:
        provider.force_flush()
        finished = batch_collector.get_finished_spans()
        if finished:
            active_exporter.export(finished)
        if owns_exporter:
            active_exporter.shutdown()
        provider.shutdown()
