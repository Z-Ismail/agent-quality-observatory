"""Telemetry must fail open: with no collector listening, the app's work is not slowed or broken."""

import socket
import time

from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from observatory import telemetry as t


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
    return port  # nothing listens here once the socket is closed


def test_spans_never_block_when_collector_is_down() -> None:
    provider = t.setup_tracing("test-app", "v1", f"http://127.0.0.1:{_closed_port()}",
                               export_timeout_s=0.5)
    tracer = provider.get_tracer("test")
    start = time.perf_counter()
    for _ in range(200):
        with t.agent_span(tracer, "agent", "v1"), t.chat_span(tracer, "ollama", "m"):
            pass
    elapsed = time.perf_counter() - start
    provider.shutdown()
    # 400 spans in well under a second: export happens off the request path.
    assert elapsed < 1.0


def test_genai_attributes() -> None:
    provider = t.setup_tracing("test-app", "v1", "http://127.0.0.1:9")
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    with t.agent_span(tracer, "analyst", "v7", conversation_id="c1"):
        with t.chat_span(tracer, "anthropic", "claude-haiku-5-5",
                         [{"role": "user", "content": "hi"}]):
            pass
        with t.tool_span(tracer, "cash_position", call_id="tc1") as span:
            t.mark_error(span, "tool failed")
    provider.shutdown()
    spans = {s.name: s for s in exporter.get_finished_spans()}
    agent = spans["invoke_agent analyst"].attributes or {}
    chat = spans["chat claude-haiku-5-5"].attributes or {}
    tool = spans["execute_tool cash_position"]
    assert agent[t.OPERATION] == "invoke_agent"
    assert agent[t.APP_VERSION] == "v7"
    assert agent[t.CONVERSATION_ID] == "c1"
    assert chat[t.REQUEST_MODEL] == "claude-haiku-5-5"
    assert chat[t.INPUT_MESSAGES] == '[{"role": "user", "content": "hi"}]'
    assert (tool.attributes or {})[t.TOOL_NAME] == "cash_position"
    assert tool.status.status_code.name == "ERROR"
