"""End-to-end check against the running stack. Run with `uv run pytest -m stack` after `make up`."""

from pathlib import Path

import pytest

from observatory import envfile, smoke


@pytest.mark.stack
def test_synthetic_run_reaches_langfuse_redacted() -> None:
    env = envfile.parse((Path(__file__).parent.parent / ".env").read_text())
    result = smoke.run(f"http://localhost:{env['OTLP_HTTP_PORT']}",
                       f"http://localhost:{env['LANGFUSE_PORT']}",
                       env["LANGFUSE_PROJECT_ID"], env["LANGFUSE_SECRET_KEY"])
    assert result.found, f"trace {result.trace_id} never arrived"
    assert result.observation_count >= 3
    assert result.pii_leaked == []
    assert result.input_masked
