# Tenants: connecting an agent

An agent joins the observatory by sending OpenTelemetry traces to the collector
(`http://localhost:4318` once `make up` has run). The observatory needs nothing from it beyond the
GenAI conventions plus a few `observatory.*` attributes:

| Attribute | On | Meaning |
| --- | --- | --- |
| `observatory.app_version` | agent span | What releases are compared by (a prompt version, a model experiment) |
| `observatory.outcome` | agent span | How the run ended; `rejected` is always kept by the sampler |
| `observatory.confidence` | agent span | The agent's own confidence, 0 to 1; low values are always kept |
| `observatory.golden.*` | a parent span | Ground truth when the run is an evaluation case: case id, pass or fail |

Tracing must be off unless configured, and must fail open (ADR 0003).

## PipeTrace

Tracing and local models: [PipeTrace pull request 1](https://github.com/Z-Ismail/pipetrace/pull/1)
(`src/pipetrace/telemetry.py`). Traffic comes from its 547-case evaluation set of planted pipeline
failures, each with a known root cause.

```bash
uv sync --all-extras
export PIPETRACE_OTEL_ENDPOINT=http://localhost:4318
export PIPETRACE_LLM_BASE_URL=http://localhost:11434      # Ollama: free
export PIPETRACE_LLM_MODEL=qwen3:8b PIPETRACE_LLM_STRONG_MODEL=
uv run pipetrace eval --diagnoser agent --split dev --per-breaker 6
```

Recorded runs of the real Claude models replay for free with `--replay evals/recordings/...`,
and are traced too, which gives real-model traces at no cost.

## nexus

Tracing and local models: [nexus pull request 7](https://github.com/Z-Ismail/nexus/pull/7)
(`src/nexus/agent/telemetry.py`). Traffic comes from its 41-question golden suite, scored against
the synthetic company's planted truths.

```bash
uv sync --extra observability
export NEXUS_OTEL_ENDPOINT=http://localhost:4318
export NEXUS_ANTHROPIC_BASE_URL=http://localhost:11434     # Ollama: free
uv run python -m evals.golden --model qwen3:8b --repeat 3
```

Both pull requests wait for review, so neither tenant is connected on its `main` branch yet.
