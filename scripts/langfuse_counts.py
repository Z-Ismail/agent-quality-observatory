"""Count what reached Langfuse since a time, per tenant: runs, model calls and tool calls.

    uv run python scripts/langfuse_counts.py --since 2026-12-17T17:00:00Z --tenant pipetrace
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from observatory import envfile


def observations(http: httpx.Client, since: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"fields": "core,basic", "limit": 100, "fromStartTime": since}
        if cursor:
            params["cursor"] = cursor
        resp = http.get("/api/public/v2/observations", params=params)
        resp.raise_for_status()
        body = resp.json()
        page = body.get("data") or []
        rows.extend(page)
        cursor = (body.get("meta") or {}).get("cursor")
        if not page or not cursor:
            return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True)
    parser.add_argument("--tenant", action="append", required=True)
    args = parser.parse_args()
    env = envfile.parse((Path.cwd() / ".env").read_text())
    headers = {"Authorization": f"Bearer {env['LANGFUSE_SECRET_KEY']}",
               "langfuse-project-id": env["LANGFUSE_PROJECT_ID"]}
    url = f"http://localhost:{env.get('LANGFUSE_PORT', '3300')}"
    with httpx.Client(base_url=url, headers=headers, timeout=30) as http:
        rows = observations(http, args.since)
    by_trace: dict[str, str] = {}
    for r in rows:
        name = str(r.get("name"))
        if name.startswith("invoke_agent "):
            by_trace[str(r.get("traceId"))] = name.removeprefix("invoke_agent ")
    counts: Counter[tuple[str, str]] = Counter()
    for r in rows:
        tenant = by_trace.get(str(r.get("traceId")), "unattached")
        name = str(r.get("name"))
        kind = ("runs" if name.startswith("invoke_agent ") else
                "model calls" if name.startswith("chat ") else "tool calls")
        counts[(tenant, kind)] += 1
    print(f"Langfuse observations since {args.since}: {len(rows)}")
    missing = False
    for tenant in args.tenant:
        line = ", ".join(f"{counts[(tenant, k)]} {k}" for k in ("runs", "model calls",
                                                                 "tool calls"))
        print(f"  {tenant}: {line}")
        missing |= counts[(tenant, "runs")] == 0
    if counts[("unattached", "runs")] or any(t == "unattached" for t, _ in counts):
        print(f"  not under a run: {sum(v for (t, _), v in counts.items() if t == 'unattached')}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
