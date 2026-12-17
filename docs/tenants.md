# Tenants: connecting an agent

The tenant apps are not changed to join the observatory (ADR 0005). Each one already calls the
Anthropic Messages API through the official SDK, and the SDK reads `ANTHROPIC_BASE_URL`. Pointing
that at the tracing gateway is the whole integration:

```bash
make up                                                     # the stack
uv run observatory gateway --tenant pipetrace --upstream ollama --model-map '*=qwen3:8b'
# in the tenant's shell:
export ANTHROPIC_BASE_URL=http://127.0.0.1:4100
```

What the gateway records, per run:

| Span | From | Attributes |
| --- | --- | --- |
| `invoke_agent <tenant>` | calls that share a system prompt and first message; ends after `--idle` seconds | `observatory.app_version`, tokens, models, `observatory.outcome`, `observatory.confidence` when the final answer is JSON with a `confidence` field |
| `chat <model>` | each Messages call | GenAI request/response model, tokens, finish reason, input and output messages |
| `execute_tool <name>` | from the response that asked for a tool to the request that returns its `tool_result` | arguments, result, error status when `is_error` is set |

With `--upstream ollama` the run costs nothing, and requests for structured output
(`messages.parse`), which Ollama doesn't support, are answered through a forced answer tool with a
schema check and up to three attempts. With `--upstream anthropic` calls go to Anthropic unchanged,
using the tenant's own key.

What the gateway can't see: anything that never reaches the model, such as an agent's internal
graph nodes or rule-based fast paths that skip the model. Ground truth (which evaluation case a run
was, and whether it passed) is joined afterwards from each tenant's own evaluation report.

## PipeTrace

Traffic comes from its 547-case evaluation set of planted pipeline failures, each with a known root
cause. Its Haiku-then-Sonnet setup maps onto local models with `--model-map`.

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:4100 ANTHROPIC_API_KEY=local
uv run pipetrace eval --diagnoser agent --split dev --per-breaker 6
```

## nexus

Traffic comes from its 41-question golden suite, scored against the synthetic company's planted
truths (results in `evals/last_run.json`).

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:4100 NEXUS_ANTHROPIC_API_KEY=local
uv run python -m evals.golden
```

nexus's own cost figures assume Claude prices whatever the gateway routes to, so the observatory
takes cost from the gateway's token counts, not from the tenant.

## Running both suites in CI

The `Tenant traffic` workflow (run by hand from the Actions tab) checks out both tenants, starts
Ollama and the stack, runs each tenant's own evaluation through its own gateway and counts the
runs that reached Langfuse. It needs one repository secret, `TENANTS_TOKEN`: a fine-grained
GitHub token with read-only Contents access to the two tenant repositories. The job log of a
public repository is public, so only the suites' printed summaries are shown there, never
reports or code.
