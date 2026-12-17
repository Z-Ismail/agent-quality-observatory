# Requirements

These are targets, written before the system exists. Results are recorded in `benchmarks/` only
after a real run, and the README quotes nothing that isn't there.

## Problem

LLM agents get worse without anyone noticing. A prompt edit, a model change, a tool returning a
new shape, or a shift in what users ask can each cut answer quality, and nothing throws an error.
Offline golden suites catch the failures someone already thought of. This system watches the
agents while they run, scores what they do, and says when quality has dropped, with a known
false-alarm rate.

## Tenants

Two real agents that I built:

| Tenant | What the agent does | Ground truth it already has |
| --- | --- | --- |
| PipeTrace | Investigates broken dbt pipelines with read-only tools and proposes a fix | A 547-case eval set of planted failures with known root causes |
| nexus | A finance analyst that answers cash questions from typed tools; code rejects any figure a tool didn't return | A 41-question golden suite |

Traffic is synthetic: replayed eval cases and generated variations. The site says so.

## Functional scope

1. **Tracing.** Both tenants emit OpenTelemetry traces using the GenAI semantic conventions: one
   agent span per run, a chat span per model call, a tool span per tool call, with token use,
   model, app version and outcome.
2. **Collection.** An OpenTelemetry Collector masks personal data before anything is stored and
   tail-samples: every error, low-confidence and rejected run is kept, plus a fixed share of the rest.
3. **Storage and review.** Self-hosted Langfuse stores traces and scores and hosts the human
   labelling queue.
4. **Evaluation.** Deterministic checks first, then LLM judges with written rubrics. Judges are
   calibrated against human labels, and their agreement is tracked over time.
5. **Regression detection.** Scores per app version are compared with a sequential test, so an
   alert carries a stated false-alarm rate.
6. **Release gate.** Before a prompt or model change ships, sampled real traces are replayed
   against the candidate in CI.
7. **Dashboards.** Quality, latency, cost per task and tool error rate per app and version.

## Non-goals

- Building a trace store. Langfuse already is one (ADR 0001).
- Hosting anything publicly. Everything runs on one machine with `make up`.
- Real customer data. There is none.

## Targets

| Target | Value | Why |
| --- | --- | --- |
| Telemetry overhead on the app | under 5 ms per run at p95, and zero failed runs with the collector down | Observability that can break the product won't be left switched on |
| PII in storage | none of the planted values, checked by `make smoke` on every change | Prompts carry user text; storage must not |
| Judge agreement with human labels | Cohen's kappa of at least 0.6 per rubric, or the rubric is not used for alerts | Below that, the judge is measuring something else |
| Regression detection | a planted 10-point drop in pass rate detected within 200 runs, with a false-alarm rate under 5% per release | An alert needs a known error rate to be trusted |
| Evaluation cost | bulk judging on a local model; paid judge calls capped at £10 for the whole project | Hard project budget of £50 across all case studies |
| Reproducibility | one command up, one down, from a clean machine | Anyone reviewing it can run it |
