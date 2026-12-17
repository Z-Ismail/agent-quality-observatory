# Agent quality observatory

LLM agents get worse without anyone noticing. A prompt edit, a model change or a tool returning a
new shape can cut answer quality, and nothing throws an error. This project watches two real
agents while they run, scores what they do, and raises an alert when quality drops, with a known
false-alarm rate.

The two agents are my own: **PipeTrace**, which investigates broken data pipelines, and **nexus**,
a finance analyst that may only state figures its tools returned. Their traffic here is synthetic:
replayed evaluation cases and generated variations.

## Status

Early. Built so far (milestone 1 of 5):

- [x] The stack in Docker Compose: OpenTelemetry Collector, self-hosted Langfuse, Prometheus, Grafana, and Ollama for Linux
- [x] Collector config: personal data masked before storage; tail sampling that keeps every error, low-confidence and rejected run
- [x] Fail-open tracing helpers using the OpenTelemetry GenAI conventions
- [x] An end-to-end smoke test: a synthetic agent run must reach Langfuse with planted personal data masked
- [x] A tracing gateway that observes unmodified agents through `ANTHROPIC_BASE_URL`, with local models via Ollama
- [ ] Real traffic from PipeTrace and nexus through the gateway (milestone 2)
- [ ] Deterministic checks and LLM judges calibrated against human labels (milestone 3)
- [ ] Sequential regression detection, planted regressions and a CI release gate (milestone 4)
- [ ] Dashboards, failure drills and benchmarks (milestone 5)

There are no results yet. Any figure this project reports will come from a committed file in
[`benchmarks/`](benchmarks/).

## How it works

```
PipeTrace, nexus --OTLP--> OpenTelemetry Collector --masked, tail-sampled--> Langfuse
                                     \--span metrics--> Prometheus --> Grafana
```

Diagrams: [docs/architecture](docs/architecture/README.md). Targets and non-goals:
[docs/requirements.md](docs/requirements.md). Decisions:

- [0001 Self-hosted Langfuse as the trace store](docs/adr/0001-self-hosted-langfuse-as-trace-store.md)
- [0002 Redact and sample in the collector](docs/adr/0002-redact-and-sample-in-the-collector.md)
- [0003 Telemetry fails open](docs/adr/0003-fail-open-telemetry.md)
- [0004 Local models for bulk work](docs/adr/0004-local-models-for-bulk-work.md)
- [0005 Trace tenants from outside, through a gateway](docs/adr/0005-trace-tenants-from-outside.md)

## Run it yourself

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
make up       # generates .env with random secrets, starts everything, waits until healthy
make smoke    # sends a synthetic agent run and checks it reached Langfuse, masked
make down     # stops it (make nuke also deletes the data)
```

Langfuse is at http://localhost:3300 (sign in with `LANGFUSE_USER_EMAIL` and
`LANGFUSE_USER_PASSWORD` from `.env`), Grafana at http://localhost:3400.

On a Mac, install [Ollama](https://ollama.com) natively so it can use the GPU. On Linux,
`make up PROFILES=ollama` runs it in the stack.

Development: `make check` runs lint, type checks, unit tests and config validation.

## Cost

Bulk traffic and judging run on local models. Paid judge calls are capped at £10 for the whole
project; the running total is in [benchmarks/spend.md](benchmarks/spend.md).

## Licence

Apache 2.0
