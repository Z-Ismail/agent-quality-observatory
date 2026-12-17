"""Command line: `observatory env` and `observatory smoke`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from observatory import envfile, smoke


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="observatory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("env", help="create .env with random secrets").set_defaults(func=_cmd_env)
    p = sub.add_parser("smoke", help="send a synthetic run and find it in Langfuse")
    p.add_argument("--timeout", type=float, default=90.0)
    p.set_defaults(func=_cmd_smoke)
    args = parser.parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
