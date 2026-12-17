"""The gateway forwards calls unchanged and turns what it sees into GenAI spans."""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel

from observatory import gateway as gw

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


SYSTEM = "You investigate failed pipeline runs."
TOOL = {"name": "read_log", "description": "Read a log",
        "input_schema": {"type": "object", "properties": {"run": {"type": "string"}}}}


def _usage(i: int = 10, o: int = 5) -> dict[str, int]:
    return {"input_tokens": i, "output_tokens": o}


def _message(content: list[dict[str, Any]], stop: str = "end_turn") -> dict[str, Any]:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "qwen3:8b",
            "content": content, "stop_reason": stop, "stop_sequence": None, "usage": _usage()}


class Upstream:
    """Scripted Messages API: returns queued replies and keeps the requests it got."""

    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        return httpx.Response(200, json=self.replies.pop(0))


class Harness:
    def __init__(self, replies: list[dict[str, Any]], upstream: str = "ollama") -> None:
        self.exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.upstream = Upstream(replies)
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(self.upstream))
        self.now = 0.0
        config = gw.Config(tenant="pipetrace", app_version="abc123", upstream=upstream,
                           upstream_url="http://ollama.test", model_map={"*": "qwen3:8b"},
                           idle_s=20)
        self.app = gw.create_app(config, provider.get_tracer("test"), client=upstream_client)
        self.gateway: gw.Gateway = self.app.state.gateway
        self.gateway.clock = lambda: self.now

    def client(self) -> anthropic.AsyncAnthropic:
        transport = httpx2.ASGITransport(app=self.app)
        return anthropic.AsyncAnthropic(api_key="sk-test", base_url="http://gateway.test",
                                        http_client=httpx2.AsyncClient(transport=transport))

    def spans(self) -> dict[str, ReadableSpan]:
        return {s.name: s for s in self.exporter.get_finished_spans()}


async def test_tool_loop_becomes_one_run_with_chat_and_tool_spans() -> None:
    h = Harness([
        _message([{"type": "tool_use", "id": "tu_1", "name": "read_log",
                   "input": {"run": "42"}}], stop="tool_use"),
        _message([{"type": "text", "text": '{"cause": "schema drift", "confidence": 0.4}'}]),
    ])
    client = h.client()
    first = {"role": "user", "content": "Run 42 failed."}
    r1 = await client.messages.create(model="claude-haiku-4-5", max_tokens=100, system=SYSTEM,
                                      tools=[TOOL], messages=[first])  # type: ignore[list-item]
    await client.messages.create(
        model="claude-haiku-4-5", max_tokens=100, system=SYSTEM, tools=[TOOL],  # type: ignore[list-item]
        messages=[first, {"role": "assistant", "content": r1.content},  # type: ignore[list-item]
                  {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu_1",
                                                "content": "column dropped", "is_error": True}]}])
    assert h.upstream.requests[0]["model"] == "qwen3:8b"   # model map applied
    assert len(h.gateway.runs) == 1                      # both calls joined one run
    h.now = 30
    assert h.gateway.close_idle() == 1

    spans = h.spans()
    agent = spans["invoke_agent pipetrace"]
    tool = spans["execute_tool read_log"]
    chats = [s for s in h.exporter.get_finished_spans() if s.name.startswith("chat ")]
    assert len(chats) == 2
    assert all(c.parent and c.parent.span_id == agent.context.span_id for c in chats)
    assert tool.parent and tool.parent.span_id == agent.context.span_id
    assert tool.status.status_code.name == "ERROR"
    assert agent.attributes is not None and tool.attributes is not None
    assert tool.attributes["gen_ai.tool.call.arguments"] == '{"run": "42"}'
    assert agent.attributes["observatory.confidence"] == 0.4
    assert agent.attributes["gen_ai.usage.input_tokens"] == 20
    assert agent.attributes["observatory.app_version"] == "abc123"
    assert agent.attributes["observatory.outcome"] == "answered"


async def test_cache_control_does_not_split_a_run() -> None:
    h = Harness([_message([{"type": "text", "text": "a"}]),
                 _message([{"type": "text", "text": "b"}])])
    client = h.client()
    plain = [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]
    cached = [{"role": "user", "content": [{"type": "text", "text": "hi",
                                            "cache_control": {"type": "ephemeral"}}]}]
    await client.messages.create(model="m", max_tokens=10, messages=plain)  # type: ignore[arg-type]
    await client.messages.create(model="m", max_tokens=10, messages=cached)  # type: ignore[arg-type]
    assert len(h.gateway.runs) == 1


class Diagnosis(BaseModel):
    cause: str
    confidence: float


async def test_structured_output_is_emulated_for_ollama() -> None:
    h = Harness([
        _message([{"type": "text", "text": "I think it is drift"}]),           # no tool call
        _message([{"type": "tool_use", "id": "a", "name": "submit_answer",
                   "input": {"cause": "drift"}}], stop="tool_use"),             # schema miss
        _message([{"type": "tool_use", "id": "b", "name": "submit_answer",
                   "input": {"cause": "drift", "confidence": 0.9}}], stop="tool_use"),
    ])
    result = await h.client().messages.parse(
        model="claude-haiku-4-5", max_tokens=100, output_format=Diagnosis,
        messages=[{"role": "user", "content": "Why?"}])
    assert result.parsed_output == Diagnosis(cause="drift", confidence=0.9)
    assert result.usage.input_tokens == 30                    # all three attempts counted
    sent = h.upstream.requests
    assert all("output_config" not in r for r in sent)
    assert sent[2]["messages"][-1]["content"][0]["is_error"] is True
    h.gateway.close_all()
    assert h.spans()["invoke_agent pipetrace"].attributes["observatory.confidence"] == 0.9  # type: ignore[index]


async def test_anthropic_upstream_passes_structured_requests_through() -> None:
    h = Harness([_message([{"type": "text", "text": '{"cause": "x", "confidence": 1}'}])],
                upstream="anthropic")
    await h.client().messages.parse(model="claude-haiku-4-5", max_tokens=10,
                                    output_format=Diagnosis,
                                    messages=[{"role": "user", "content": "Why?"}])
    assert "output_config" in h.upstream.requests[0]


async def test_tracing_failure_does_not_reach_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness([_message([{"type": "text", "text": "fine"}])])

    def broken(*_: Any) -> None:
        raise RuntimeError("tracer exploded")

    monkeypatch.setattr(h.gateway, "_record", broken)
    reply = await h.client().messages.create(model="m", max_tokens=10,
                                             messages=[{"role": "user", "content": "hi"}])
    assert reply.content[0].text == "fine"  # type: ignore[union-attr]


def test_model_map_parsing() -> None:
    assert gw.parse_model_map("claude-haiku-4-5=qwen3:8b, *=qwen3:1.7b,bad") == {
        "claude-haiku-4-5": "qwen3:8b", "*": "qwen3:1.7b"}


async def test_a_run_with_a_call_in_flight_is_not_closed() -> None:
    h = Harness([])
    run = h.gateway._run_for({"messages": [{"role": "user", "content": "hi"}]})
    run.in_flight = 1
    h.now = 100
    assert h.gateway.close_idle() == 0
    run.in_flight = 0
    assert h.gateway.close_idle() == 1


async def test_unreachable_upstream_is_a_502_not_a_crash() -> None:
    h = Harness([])

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    h.gateway.client = httpx.AsyncClient(transport=httpx.MockTransport(down))
    with pytest.raises(anthropic.APIStatusError) as err:
        await h.client().with_options(max_retries=0).messages.create(
            model="m", max_tokens=10, messages=[{"role": "user", "content": "hi"}])
    assert err.value.status_code == 502
