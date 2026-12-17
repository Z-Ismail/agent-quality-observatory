"""Command line: `observatory env`, `observatory smoke` and `observatory gateway`."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from observatory import envfile, smoke, telemetry
from observatory import gateway as gw


def _cmd_env(_: argparse.Namespace) -> int:
    generated = envfile.write_env(Path.cwd())
    print(f".env ready ({len(generated)} secrets generated)")
    return 0


def _cmd_smoke(args: argparse.Namespace) -> int:
    env = envfile.parse((Path.cwd() / ".env").read_text())
    langfuse = f"http://localhost:{env.get('LANGFUSE_PORT', '3300')}"
    otlp = f"http://localhost:{env.get('OTLP_HTTP_PORT', '4318')}"
    result = smoke.run(otlp, langfuse, env["LANGFUSE_PROJECT_ID"], env["LANGFUSE_SECRET_KEY"],
                       timeout_s=args.timeout)
    if not result.found:
        print(f"FAIL: trace {result.trace_id} not in Langfuse after {result.seconds}s")
        return 1
    if result.pii_leaked:
        print(f"FAIL: trace {result.trace_id} stored unmasked values: {result.pii_leaked}")
        return 1
    if not result.input_masked:
        print(f"FAIL: trace {result.trace_id} has no masked prompt text; was the input stored?")
        return 1
    print(f"OK: trace {result.trace_id} stored with {result.observation_count} observations, "
          f"personal data masked, {result.seconds}s end to end")
    print(f"    {langfuse}/project/{env.get('LANGFUSE_PROJECT_ID', 'agents')}"
          f"/traces/{result.trace_id}")
    return 0


def _cmd_gateway(args: argparse.Namespace) -> int:
    import uvicorn

    upstream_url = args.upstream_url or (
        "http://localhost:11434" if args.upstream == "ollama" else gw.ANTHROPIC_URL)
    config = gw.Config(tenant=args.tenant, app_version=args.app_version,
                       upstream=args.upstream, upstream_url=upstream_url,
                       model_map=gw.parse_model_map(args.model_map), idle_s=args.idle)
    provider = telemetry.setup_tracing(f"{args.tenant}-via-gateway", args.app_version,
                                       args.otlp)
    app = gw.create_app(config, provider.get_tracer("observatory.gateway"),
                        on_shutdown=provider.shutdown)
    print(f"gateway for {args.tenant}: set ANTHROPIC_BASE_URL=http://127.0.0.1:{args.port}"
          f" (upstream {args.upstream} at {upstream_url})")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="observatory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("env", help="create .env with random secrets").set_defaults(func=_cmd_env)
    p = sub.add_parser("smoke", help="send a synthetic run and find it in Langfuse")
    p.add_argument("--timeout", type=float, default=90.0)
    p.set_defaults(func=_cmd_smoke)
    g = sub.add_parser("gateway", help="trace an agent from outside via ANTHROPIC_BASE_URL")
    g.add_argument("--tenant", required=True, help="name for the agent, e.g. nexus")
    g.add_argument("--app-version", default="unknown", help="e.g. the tenant's git sha")
    g.add_argument("--upstream", choices=["anthropic", "ollama"], default="ollama")
    g.add_argument("--upstream-url", default="")
    g.add_argument("--model-map", default="", help="e.g. '*=qwen3:8b'")
    g.add_argument("--port", type=int, default=4100)
    g.add_argument("--idle", type=float, default=20.0, help="seconds before a run is closed")
    g.add_argument("--otlp", default=os.environ.get("OTLP_ENDPOINT", "http://localhost:4318"))
    g.set_defaults(func=_cmd_gateway)
    args = parser.parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
