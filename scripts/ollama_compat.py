"""Contract test: can the tenant agents' Anthropic SDK code run unchanged against Ollama?

Both tenants call Claude through the Anthropic Python SDK. Ollama serves an Anthropic-compatible
/v1/messages endpoint, so pointing the SDK's base_url at Ollama should be enough, but its docs
list gaps (no tool_choice, no prompt caching, no structured outputs). This script checks each
feature the tenants use and prints one line per check, so the answer comes from a real run.

Usage: uv run python scripts/ollama_compat.py --model qwen3:1.7b [--base-url http://localhost:11434]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

import anthropic
from pydantic import BaseModel

TOOL = {
    "name": "get_cash_position",
    "description": "Return the cash balance for an account on a date.",
    "input_schema": {
        "type": "object",
        "properties": {"account": {"type": "string"}, "date": {"type": "string"}},
        "required": ["account"],
    },
}
CACHE = {"type": "ephemeral"}


class Verdict(BaseModel):
    category: str
    confident: bool


def check(name: str, fn: Callable[[], str]) -> bool:
    try:
        detail = fn()
        print(f"PASS  {name}: {detail}")
        return True
    except Exception as e:  # noqa: BLE001 - report every failure, keep checking
        print(f"FAIL  {name}: {type(e).__name__}: {str(e)[:200]}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://localhost:11434")
    args = ap.parse_args()
    client = anthropic.Anthropic(base_url=args.base_url, api_key="ollama", timeout=600)
    m = args.model

    def plain() -> str:
        r = client.messages.create(model=m, max_tokens=256,
                                   messages=[{"role": "user", "content": "Say OK."}])
        return f"stop={r.stop_reason} in={r.usage.input_tokens} out={r.usage.output_tokens}"

    def system_blocks_with_cache_control() -> str:
        r = client.messages.create(
            model=m, max_tokens=256,
            system=[{"type": "text", "text": "You are terse.", "cache_control": CACHE}],
            messages=[{"role": "user", "content": [
                {"type": "text", "text": "Say OK.", "cache_control": CACHE}]}])
        return f"accepted, stop={r.stop_reason}"

    def tool_round_trip() -> str:
        msgs: list[dict[str, Any]] = [{"role": "user", "content":
                                       "What is the cash position of account ACC-1? Use the tool."}]
        r = client.messages.create(model=m, max_tokens=1024, tools=[TOOL], messages=msgs)
        uses = [b for b in r.content if b.type == "tool_use"]
        if not uses:
            raise RuntimeError(f"no tool_use block (stop={r.stop_reason})")
        tu = uses[0]
        msgs.append({"role": "assistant", "content": [
            b.model_dump(exclude_none=True) for b in r.content]})
        msgs.append({"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": tu.id,
            "content": json.dumps({"balance_gbp": 41250.0})}]})
        r2 = client.messages.create(model=m, max_tokens=1024, tools=[TOOL], messages=msgs)
        text = " ".join(b.text for b in r2.content if b.type == "text")
        return f"called {tu.name}({json.dumps(tu.input)}), then answered: {text[:80]!r}"

    def tool_error_result() -> str:
        msgs: list[dict[str, Any]] = [
            {"role": "user", "content": "Check ACC-2 with the tool."},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1",
                                                "name": "get_cash_position",
                                                "input": {"account": "ACC-2"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                          "content": "account not found", "is_error": True}]}]
        r = client.messages.create(model=m, max_tokens=512, tools=[TOOL], messages=msgs)
        return f"accepted is_error, stop={r.stop_reason}"

    def tool_choice_none() -> str:
        r = client.messages.create(model=m, max_tokens=256, tools=[TOOL],
                                   tool_choice={"type": "none"},
                                   messages=[{"role": "user", "content": "Say OK."}])
        return f"accepted, stop={r.stop_reason}"

    def structured_output_parse() -> str:
        r = client.messages.parse(model=m, max_tokens=1024, output_format=Verdict,
                                  messages=[{"role": "user", "content":
                                             "A column was renamed upstream. Classify it."}])
        if r.parsed_output is None:
            raise RuntimeError("no parsed output")
        return f"parsed {r.parsed_output.model_dump()}"

    results = [
        check("plain message", plain),
        check("cache_control on system and messages", system_blocks_with_cache_control),
        check("tool call and tool_result round trip", tool_round_trip),
        check("tool_result with is_error", tool_error_result),
        check("tool_choice none", tool_choice_none),
        check("structured output (messages.parse)", structured_output_parse),
    ]
    print(f"{sum(results)}/{len(results)} passed with {m}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
