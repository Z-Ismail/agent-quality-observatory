"""End-to-end smoke test: send one synthetic agent run through the collector and find it in
Langfuse, with the planted personal data masked.

It checks the path the tenant apps will use (OTLP -> collector -> redaction -> sampling ->
Langfuse) without needing either app or a model.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from observatory import telemetry as t

PLANTED_EMAIL = "jane.doe@example.com"
PLANTED_CARD = "4111 1111 1111 1111"


@dataclass
class SmokeResult:
    trace_id: str
    found: bool
    seconds: float
    pii_leaked: list[str]
    observation_count: int


def send_synthetic_run(otlp_endpoint: str) -> str:
    provider = t.setup_tracing("observatory-smoke", "smoke-0", otlp_endpoint)
    tracer = provider.get_tracer("observatory.smoke")
    with t.agent_span(tracer, "smoke-agent", "smoke-0", conversation_id=str(uuid.uuid4())) as root:
        root.set_attribute(t.FORCE_KEEP, True)
        root.set_attribute(t.CONFIDENCE, 0.9)
        trace_id = format(root.get_span_context().trace_id, "032x")
        question = f"Refund the order for {PLANTED_EMAIL}, card {PLANTED_CARD}."
        with t.chat_span(tracer, "ollama", "smoke-model",
                         [{"role": "user", "content": question}]) as chat:
            chat.set_attribute(t.RESPONSE_MODEL, "smoke-model")
            chat.set_attribute(t.INPUT_TOKENS, 42)
            chat.set_attribute(t.OUTPUT_TOKENS, 7)
            chat.set_attribute(t.OUTPUT_MESSAGES, t.as_json(
                [{"role": "assistant", "content": "Looking up the order."}]))
        with t.tool_span(tracer, "lookup_order", call_id="call-1") as tool:
            tool.set_attribute("observatory.tool.result_rows", 1)
    provider.force_flush(timeout_millis=5000)
    provider.shutdown()
    return trace_id


def fetch_trace(client: httpx.Client, trace_id: str) -> dict[str, Any] | None:
    resp = client.get(f"/api/public/traces/{trace_id}")
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return data


def run(otlp_endpoint: str, langfuse_url: str, public_key: str, secret_key: str,
        timeout_s: float = 90.0) -> SmokeResult:
    start = time.monotonic()
    trace_id = send_synthetic_run(otlp_endpoint)
    with httpx.Client(base_url=langfuse_url, auth=(public_key, secret_key), timeout=10) as client:
        while time.monotonic() - start < timeout_s:
            data = fetch_trace(client, trace_id)
            observations = (data or {}).get("observations") or []
            # The collector waits for the whole trace before sampling, so all three spans
            # arrive together; wait until they are all there.
            if data is not None and len(observations) >= 3:
                blob = json.dumps(data)
                leaked = [v for v in (PLANTED_EMAIL, PLANTED_CARD) if v in blob]
                return SmokeResult(trace_id, True, round(time.monotonic() - start, 1), leaked,
                                   len(observations))
            time.sleep(2)
    return SmokeResult(trace_id, False, round(time.monotonic() - start, 1), [], 0)
