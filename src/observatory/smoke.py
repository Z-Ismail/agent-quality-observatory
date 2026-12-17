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
from datetime import UTC, datetime, timedelta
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
    # True when the prompt text itself was stored, with the planted values masked. Guards
    # against a false pass where nothing leaks only because the input was never stored.
    input_masked: bool = False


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


def fetch_observations(client: httpx.Client, trace_id: str, since: str) -> list[dict[str, Any]]:
    """Read a trace's observations through the v2 Observations API, which shows data ingested
    with `x-langfuse-ingestion-version: 4` in real time (the legacy traces API can lag)."""
    resp = client.get("/api/public/v2/observations", params={
        "traceId": trace_id, "fields": "core,basic,io", "limit": 100, "fromStartTime": since,
    })
    resp.raise_for_status()
    data: list[dict[str, Any]] = resp.json().get("data") or []
    return data


def run(otlp_endpoint: str, langfuse_url: str, project_id: str, secret_key: str,
        timeout_s: float = 90.0) -> SmokeResult:
    start = time.monotonic()
    since = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    trace_id = send_synthetic_run(otlp_endpoint)
    headers = {"Authorization": f"Bearer {secret_key}", "langfuse-project-id": project_id}
    with httpx.Client(base_url=langfuse_url, headers=headers, timeout=10) as client:
        while time.monotonic() - start < timeout_s:
            observations = fetch_observations(client, trace_id, since)
            # The collector waits for the whole trace before sampling, so all three spans
            # arrive together; wait until they are all there.
            if len(observations) >= 3:
                blob = json.dumps(observations)
                leaked = [v for v in (PLANTED_EMAIL, PLANTED_CARD) if v in blob]
                inputs = " ".join(str(o.get("input") or "") for o in observations)
                masked = "Refund the order" in inputs and "****" in inputs
                return SmokeResult(trace_id, True, round(time.monotonic() - start, 1), leaked,
                                   len(observations), masked)
            time.sleep(2)
    return SmokeResult(trace_id, False, round(time.monotonic() - start, 1), [], 0)
