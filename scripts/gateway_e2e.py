"""End-to-end check of the tracing gateway with a real local model.

A tiny tool-using agent (written the way the tenants are: the plain Anthropic SDK, no tracing
code) talks to a local Ollama model through the gateway. The script then reads the run back
from Langfuse and checks that it holds an agent span, chat spans and the tool span, and that a
structured answer came back through `messages.parse` even though Ollama has no structured
outputs.

    uv run python scripts/gateway_e2e.py --gateway http://127.0.0.1:4100 --model qwen3:1.7b
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anthropic
import httpx
from pydantic import BaseModel

from observatory import envfile

TOOLS: list[Any] = [{
    "name": "order_status",
    "description": "Look up the delivery status of an order by its number.",
    "input_schema": {"type": "object", "properties": {"order": {"type": "string"}},
                     "required": ["order"]},
}]
STATUS = {"A-1001": "delayed: the courier missed the pickup"}


class Verdict(BaseModel):
    status: str
    confidence: float


def agent(client: anthropic.Anthropic) -> Verdict:
    system = "You are a support agent. Use the order_status tool, then answer briefly."
    messages: list[Any] = [{"role": "user", "content": "Where is order A-1001?"}]
    for _ in range(4):
        reply = client.messages.create(model="claude-haiku-4-5", max_tokens=512, system=system,
                                       tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": reply.content})
        calls = [b for b in reply.content if b.type == "tool_use"]
        if not calls:
            break
        messages.append({"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": c.id,
            "content": STATUS.get(str(c.input.get("order")), "unknown order")} for c in calls]})
    messages.append({"role": "user", "content": "Give the status and your confidence (0-1)."})
    parsed = client.messages.parse(model="claude-haiku-4-5", max_tokens=512, system=system,
                                   tools=TOOLS, messages=messages, output_format=Verdict)
    assert parsed.parsed_output is not None
    return parsed.parsed_output


def find_run(langfuse: str, project: str, secret: str, since: str, timeout_s: float
             ) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {secret}", "langfuse-project-id": project}
    deadline = time.monotonic() + timeout_s
    with httpx.Client(base_url=langfuse, headers=headers, timeout=10) as http:
        while time.monotonic() < deadline:
            resp = http.get("/api/public/v2/observations", params={
                "fields": "core,basic", "limit": 100, "fromStartTime": since})
            resp.raise_for_status()
            rows: list[dict[str, Any]] = resp.json().get("data") or []
            agents = [r for r in rows if str(r.get("name")).startswith("invoke_agent e2e")]
            if agents:
                trace_id = agents[0].get("traceId")
                return [r for r in rows if r.get("traceId") == trace_id]
            time.sleep(3)
    return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway", default="http://127.0.0.1:4100")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    env = envfile.parse((Path.cwd() / ".env").read_text())
    since = datetime.now(UTC).isoformat()

    client = anthropic.Anthropic(api_key="unused", base_url=args.gateway, timeout=600)
    verdict = agent(client)
    print(f"agent answered: {verdict}")

    rows = find_run(f"http://localhost:{env.get('LANGFUSE_PORT', '3300')}",
                    env["LANGFUSE_PROJECT_ID"], env["LANGFUSE_SECRET_KEY"], since, args.timeout)
    names = sorted(str(r.get("name")) for r in rows)
    print("observations:", names)
    failures = []
    if not any(n.startswith("invoke_agent e2e") for n in names):
        failures.append("no agent span")
    if sum(n.startswith("chat ") for n in names) < 2:
        failures.append("fewer than two chat spans")
    # Langfuse names tool observations after the tool itself
    if not {"execute_tool order_status", "order_status"} & set(names):
        failures.append("no tool span (did the model call the tool?)")
    for failure in failures:
        print("FAIL:", failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
