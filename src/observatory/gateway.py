"""Tracing gateway: sees an agent from outside, with no change to the agent's code.

The tenant apps already talk to the Anthropic Messages API through the official SDK, and the
SDK reads `ANTHROPIC_BASE_URL`. Pointing that variable at this gateway is the only change a
tenant needs. The gateway forwards each call (to Anthropic, or to a local Ollama model) and
turns what it saw into OpenTelemetry GenAI spans:

* `chat <model>`: one per Messages call, with tokens, stop reason, input and output.
* `execute_tool <name>`: the gap between a response that asked for a tool and the next request
  that carries its `tool_result`, so tool time and tool errors show up without hooks.
* `invoke_agent <tenant>`: one per run. Calls belong to the same run when they share the system
  prompt and first message (an agent loop resends its history). A run ends after `idle_s`.

Ollama has no structured outputs (benchmarks/ollama-compat.md), so for a local model the
gateway turns `output_config.format` into a forced answer tool and hands the SDK back a JSON
text block, which `messages.parse` accepts. Up to three attempts, schema-checked.

Telemetry stays fail-open: a tracing error never changes what the agent receives.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import jsonschema
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from observatory import telemetry as t

log = logging.getLogger("observatory.gateway")

ANTHROPIC_URL = "https://api.anthropic.com"
ANSWER_TOOL = "submit_answer"
FORWARDED_HEADERS = ("x-api-key", "authorization", "anthropic-version", "anthropic-beta")
STRUCTURED_ATTEMPTS = 3


@dataclass(frozen=True)
class Config:
    tenant: str
    app_version: str = "unknown"
    upstream: str = "anthropic"          # "anthropic" or "ollama"
    upstream_url: str = ANTHROPIC_URL
    model_map: dict[str, str] = field(default_factory=dict)   # "*" matches any model
    idle_s: float = 20.0
    timeout_s: float = 600.0

    def model_for(self, requested: str) -> str:
        return self.model_map.get(requested) or self.model_map.get("*") or requested


def parse_model_map(text: str) -> dict[str, str]:
    """`claude-haiku-4-5=qwen3:8b,*=qwen3:8b` -> dict."""
    pairs = (item.split("=", 1) for item in text.split(",") if "=" in item)
    return {k.strip(): v.strip() for k, v in pairs if k.strip() and v.strip()}


# ---------------------------------------------------------------- runs


def _strip(value: Any) -> Any:
    """Drop cache_control so the same history hashes the same whether cached or not."""
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k != "cache_control"}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def run_key(body: dict[str, Any]) -> str:
    messages = body.get("messages") or []
    head = {"system": _strip(body.get("system")), "first": _strip(messages[:1])}
    return hashlib.sha256(t.as_json(head).encode()).hexdigest()[:16]


@dataclass
class PendingTool:
    name: str
    arguments: Any
    started_ns: int


@dataclass
class Run:
    key: str
    span: Span
    last_seen: float
    calls: int = 0
    in_flight: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: set[str] = field(default_factory=set)
    pending: dict[str, PendingTool] = field(default_factory=dict)


class Gateway:
    def __init__(self, config: Config, tracer: trace.Tracer, client: httpx.AsyncClient,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self.tracer = tracer
        self.client = client
        self.clock = clock
        self.runs: dict[str, Run] = {}

    # ---- run lifecycle

    def _run_for(self, body: dict[str, Any]) -> Run:
        key = run_key(body)
        run = self.runs.get(key)
        if run is None:
            span = self.tracer.start_span(f"invoke_agent {self.config.tenant}")
            span.set_attribute(t.OPERATION, "invoke_agent")
            span.set_attribute(t.AGENT_NAME, self.config.tenant)
            span.set_attribute(t.APP_VERSION, self.config.app_version)
            span.set_attribute(t.CONVERSATION_ID, key)
            first = (body.get("messages") or [{}])[0]
            span.set_attribute(t.INPUT_MESSAGES, t.as_json([first]))
            run = Run(key=key, span=span, last_seen=self.clock())
            self.runs[key] = run
        run.last_seen = self.clock()
        return run

    def close_idle(self, now: float | None = None) -> int:
        now = self.clock() if now is None else now
        idle = [r for r in self.runs.values()
                if not r.in_flight and now - r.last_seen >= self.config.idle_s]
        for run in idle:
            self._close(run)
        return len(idle)

    def close_all(self) -> None:
        for run in list(self.runs.values()):
            self._close(run)

    def _close(self, run: Run) -> None:
        self.runs.pop(run.key, None)
        for call_id, tool in run.pending.items():   # asked for, never answered
            self._tool_span(run, call_id, tool, None, error="no tool_result came back")
        span = run.span
        span.set_attribute(t.INPUT_TOKENS, run.input_tokens)
        span.set_attribute(t.OUTPUT_TOKENS, run.output_tokens)
        span.set_attribute("observatory.model_calls", run.calls)
        span.set_attribute("observatory.models", ",".join(sorted(run.models)))
        span.end()

    # ---- tool spans from the conversation itself

    def _tool_span(self, run: Run, call_id: str, tool: PendingTool, result: Any,
                   error: str | None = None) -> None:
        ctx = trace.set_span_in_context(run.span)
        span = self.tracer.start_span(f"execute_tool {tool.name}", context=ctx,
                                      start_time=tool.started_ns)
        span.set_attribute(t.OPERATION, "execute_tool")
        span.set_attribute(t.TOOL_NAME, tool.name)
        span.set_attribute(t.TOOL_CALL_ID, call_id)
        span.set_attribute("gen_ai.tool.call.arguments", t.as_json(tool.arguments))
        if result is not None:
            span.set_attribute("gen_ai.tool.call.result", t.as_json(result))
        if error:
            span.set_status(Status(StatusCode.ERROR, error))
        span.end()

    def _settle_tools(self, run: Run, body: dict[str, Any]) -> None:
        messages = body.get("messages") or []
        last = messages[-1] if messages else {}
        content = last.get("content") if isinstance(last, dict) else None
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tool = run.pending.pop(str(block.get("tool_use_id")), None)
            if tool is None:
                continue
            error = "tool returned an error" if block.get("is_error") else None
            self._tool_span(run, str(block.get("tool_use_id")), tool, block.get("content"),
                            error)

    # ---- the request

    async def messages(self, request: Request) -> Response:
        body = await request.json()
        headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARDED_HEADERS}
        run: Run | None = None
        try:
            run = self._run_for(body)
            run.in_flight += 1
            self._settle_tools(run, body)
        except Exception:  # fail open
            log.exception("tracing failed before the call")
        start_ns = time.time_ns()
        try:
            status, payload = await self._forward(body, headers)
        except httpx.HTTPError as exc:
            status, payload = 502, {"type": "error", "error": {
                "type": "api_error", "message": f"upstream unreachable: {exc}"}}
        if run is not None:
            run.in_flight -= 1
            run.last_seen = self.clock()
            try:
                self._record(run, body, status, payload, start_ns)
            except Exception:
                log.exception("tracing failed after the call")
        return JSONResponse(payload, status_code=status)

    async def _post(self, body: dict[str, Any], headers: dict[str, str]
                    ) -> tuple[int, dict[str, Any]]:
        if self.config.upstream == "ollama":
            headers = {"x-api-key": "ollama", "anthropic-version": "2023-06-01"}
        response = await self.client.post(f"{self.config.upstream_url.rstrip('/')}/v1/messages",
                                          json=body, headers=headers,
                                          timeout=self.config.timeout_s)
        try:
            data = response.json()
        except ValueError:
            data = {"type": "error", "error": {"type": "api_error", "message": response.text}}
        return response.status_code, data

    async def _forward(self, body: dict[str, Any], headers: dict[str, str]
                       ) -> tuple[int, dict[str, Any]]:
        upstream = dict(body)
        upstream["model"] = self.config.model_for(str(body.get("model", "")))
        schema = structured_schema(body)
        if self.config.upstream == "ollama" and schema is not None:
            return await self._structured_via_tool(upstream, schema, headers)
        return await self._post(upstream, headers)

    async def _structured_via_tool(self, body: dict[str, Any], schema: dict[str, Any],
                                   headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        request = {k: v for k, v in body.items() if k != "output_config"}
        request["tools"] = [*(body.get("tools") or []), {
            "name": ANSWER_TOOL,
            "description": "Submit the final answer. Call this exactly once.",
            "input_schema": schema,
        }]
        messages = list(body.get("messages") or [])
        usage = {"input_tokens": 0, "output_tokens": 0}
        status: int = 500
        data: dict[str, Any] = {}
        for _ in range(STRUCTURED_ATTEMPTS):
            status, data = await self._post({**request, "messages": messages}, headers)
            if status != 200:
                return status, data
            for key in usage:
                usage[key] += int((data.get("usage") or {}).get(key) or 0)
            content = data.get("content") or []
            call = next((b for b in content if b.get("type") == "tool_use"
                         and b.get("name") == ANSWER_TOOL), None)
            messages.append({"role": "assistant", "content": content})
            if call is None:
                messages.append({"role": "user", "content":
                                 f"Answer by calling the {ANSWER_TOOL} tool."})
                continue
            problem = schema_problem(call.get("input"), schema)
            if problem is None:
                data["content"] = [{"type": "text", "text": json.dumps(call.get("input"))}]
                data["stop_reason"] = "end_turn"
                data["usage"] = {**(data.get("usage") or {}), **usage}
                return 200, data
            messages.append({"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": call.get("id"), "is_error": True,
                "content": f"That answer does not match the schema: {problem}. Call "
                           f"{ANSWER_TOOL} again with a corrected answer."}]})
        data["usage"] = {**(data.get("usage") or {}), **usage}
        return status, data

    def _record(self, run: Run, body: dict[str, Any], status: int, data: dict[str, Any],
                start_ns: int) -> None:
        requested = str(body.get("model", ""))
        ctx = trace.set_span_in_context(run.span)
        span = self.tracer.start_span(f"chat {requested}", context=ctx, start_time=start_ns)
        span.set_attribute(t.OPERATION, "chat")
        span.set_attribute(t.PROVIDER, self.config.upstream)
        span.set_attribute(t.REQUEST_MODEL, requested)
        span.set_attribute(t.INPUT_MESSAGES, t.as_json(_strip(body.get("messages"))))
        if structured_schema(body) is not None:
            span.set_attribute("observatory.structured", True)
        run.calls += 1
        if status != 200:
            message = str((data.get("error") or {}).get("message") or status)
            span.set_status(Status(StatusCode.ERROR, message))
            run.span.set_attribute(t.OUTCOME, "model_error")
            span.end()
            return
        model = str(data.get("model") or self.config.model_for(requested))
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("input_tokens") or 0)
        tokens_out = int(usage.get("output_tokens") or 0)
        run.models.add(model)
        run.input_tokens += tokens_in
        run.output_tokens += tokens_out
        content = data.get("content") or []
        span.set_attribute(t.RESPONSE_MODEL, model)
        span.set_attribute(t.INPUT_TOKENS, tokens_in)
        span.set_attribute(t.OUTPUT_TOKENS, tokens_out)
        span.set_attribute("gen_ai.response.finish_reasons", [str(data.get("stop_reason"))])
        span.set_attribute(t.OUTPUT_MESSAGES, t.as_json(content))
        span.end()
        now_ns = time.time_ns()
        for block in content:
            if block.get("type") == "tool_use":
                run.pending[str(block.get("id"))] = PendingTool(
                    str(block.get("name")), block.get("input"), now_ns)
        if data.get("stop_reason") != "tool_use":
            self._note_answer(run, content)

    def _note_answer(self, run: Run, content: list[dict[str, Any]]) -> None:
        text = "".join(str(b.get("text", "")) for b in content if b.get("type") == "text")
        run.span.set_attribute(t.OUTPUT_MESSAGES, t.as_json(content))
        run.span.set_attribute(t.OUTCOME, "answered")
        with contextlib.suppress(ValueError):
            answer = json.loads(text)
            confidence = answer.get("confidence") if isinstance(answer, dict) else None
            if isinstance(confidence, int | float) and not isinstance(confidence, bool):
                run.span.set_attribute(t.CONFIDENCE, float(confidence))


def structured_schema(body: dict[str, Any]) -> dict[str, Any] | None:
    fmt = (body.get("output_config") or {}).get("format") or {}
    schema = fmt.get("schema") if fmt.get("type") == "json_schema" else None
    return schema if isinstance(schema, dict) else None


def schema_problem(value: Any, schema: dict[str, Any]) -> str | None:
    try:
        jsonschema.validate(value, schema)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "answer"
        return f"{where}: {exc.message}"
    except jsonschema.SchemaError:
        return None   # can't check it here; let the SDK's own validation decide
    return None


# ---------------------------------------------------------------- app


def create_app(config: Config, tracer: trace.Tracer,
               client: httpx.AsyncClient | None = None,
               on_shutdown: Callable[[], None] | None = None) -> Starlette:
    http = client or httpx.AsyncClient()
    gateway = Gateway(config, tracer, http)

    async def messages(request: Request) -> Response:
        return await gateway.messages(request)

    async def health(_: Request) -> Response:
        return JSONResponse({"ok": True, "open_runs": len(gateway.runs)})

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async def reaper() -> None:
            while True:
                await asyncio.sleep(1.0)
                with contextlib.suppress(Exception):
                    gateway.close_idle()
        task = asyncio.create_task(reaper())
        try:
            yield
        finally:
            task.cancel()
            gateway.close_all()
            if client is None:
                await http.aclose()
            if on_shutdown:
                on_shutdown()

    app = Starlette(routes=[
        Route("/v1/messages", messages, methods=["POST"]),
        Route("/health", health),
    ], lifespan=lifespan)
    app.state.gateway = gateway
    return app
