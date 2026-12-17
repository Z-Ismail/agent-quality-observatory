"""Fail-open OpenTelemetry setup and GenAI span helpers.

The rule for every tenant app: telemetry must never slow a request noticeably or break it.
Spans are exported in the background with short timeouts and bounded queues, so if the
collector is down the app carries on and the spans are dropped.

Attribute names follow the OpenTelemetry GenAI semantic conventions (still in Development
status, so names can change; they are kept in one place here).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, Status, StatusCode

# GenAI semantic convention keys
OPERATION = "gen_ai.operation.name"
PROVIDER = "gen_ai.provider.name"
REQUEST_MODEL = "gen_ai.request.model"
RESPONSE_MODEL = "gen_ai.response.model"
INPUT_TOKENS = "gen_ai.usage.input_tokens"
OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
AGENT_NAME = "gen_ai.agent.name"
TOOL_NAME = "gen_ai.tool.name"
TOOL_CALL_ID = "gen_ai.tool.call.id"
CONVERSATION_ID = "gen_ai.conversation.id"
INPUT_MESSAGES = "gen_ai.input.messages"
OUTPUT_MESSAGES = "gen_ai.output.messages"

# Observatory keys (never redacted by the collector; see otel/collector.yaml)
APP_VERSION = "observatory.app_version"
CONFIDENCE = "observatory.confidence"
OUTCOME = "observatory.outcome"
FORCE_KEEP = "observatory.force_keep"


def setup_tracing(service_name: str, app_version: str, endpoint: str,
                  export_timeout_s: float = 2.0) -> TracerProvider:
    """Create a tracer provider that exports to `endpoint` (OTLP/HTTP) without ever blocking.

    `endpoint` is the collector's base URL, e.g. http://localhost:4318.
    """
    resource = Resource.create({
        "service.name": service_name,
        "service.version": app_version,
    })
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces",
                                timeout=export_timeout_s)
    provider.add_span_processor(BatchSpanProcessor(
        exporter,
        max_queue_size=2048,           # bounded: when full, new spans are dropped, not queued
        schedule_delay_millis=1000,
        export_timeout_millis=int(export_timeout_s * 1000),
    ))
    return provider


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


@contextmanager
def agent_span(tracer: trace.Tracer, agent: str, app_version: str,
               conversation_id: str | None = None) -> Iterator[Span]:
    with tracer.start_as_current_span(f"invoke_agent {agent}") as span:
        span.set_attribute(OPERATION, "invoke_agent")
        span.set_attribute(AGENT_NAME, agent)
        span.set_attribute(APP_VERSION, app_version)
        if conversation_id:
            span.set_attribute(CONVERSATION_ID, conversation_id)
        yield span


@contextmanager
def chat_span(tracer: trace.Tracer, provider: str, model: str,
              messages: list[dict[str, Any]] | None = None) -> Iterator[Span]:
    with tracer.start_as_current_span(f"chat {model}") as span:
        span.set_attribute(OPERATION, "chat")
        span.set_attribute(PROVIDER, provider)
        span.set_attribute(REQUEST_MODEL, model)
        if messages is not None:
            span.set_attribute(INPUT_MESSAGES, as_json(messages))
        yield span


@contextmanager
def tool_span(tracer: trace.Tracer, tool: str, call_id: str | None = None) -> Iterator[Span]:
    with tracer.start_as_current_span(f"execute_tool {tool}") as span:
        span.set_attribute(OPERATION, "execute_tool")
        span.set_attribute(TOOL_NAME, tool)
        if call_id:
            span.set_attribute(TOOL_CALL_ID, call_id)
        yield span


def mark_error(span: Span, message: str) -> None:
    span.set_status(Status(StatusCode.ERROR, message))
