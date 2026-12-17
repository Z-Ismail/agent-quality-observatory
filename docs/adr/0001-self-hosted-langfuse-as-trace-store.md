# 0001. Use self-hosted Langfuse as the trace store

- Status: accepted
- Date: 2026-12-17

## Context

The observatory needs somewhere to keep traces, attach scores to them, and let a person label runs
for judge calibration. Storing and browsing traces is a solved problem. Calibrated judging and
regression detection on top of them are not, and that is where the effort should go. The project
budget is £50 across all case studies, so a paid hosted tier is out.

## Options considered

1. **Build a store (ClickHouse or Postgres tables plus a UI).** Full control, but weeks spent on
   something that already exists, and a worse UI at the end.
2. **Arize Phoenix.** One container, OpenTelemetry native, good trace views. Its annotation
   features are thinner for a structured labelling queue with several reviewers' rubrics.
3. **Langfuse, self-hosted.** Accepts OTLP over HTTP at `/api/public/otel`, stores scores against
   traces and observations, has annotation queues for human labelling, and runs from Docker. It
   needs Postgres, ClickHouse, Redis and an S3-compatible store, so it is heavier to run.
4. **Grafana Tempo.** Excellent for traces, but no notion of scores or labelling.

## Decision

Langfuse, self-hosted with Docker Compose, receiving traces only through the OpenTelemetry
Collector, never from a vendor SDK inside the apps.

## Consequences

- The apps depend only on OpenTelemetry. Swapping the store means changing one exporter in
  `otel/collector.yaml`.
- Six containers for storage instead of one. Acceptable on a laptop; at a larger scale ClickHouse
  would be run as its own managed service.
- MinIO no longer publishes images on Docker Hub, so the S3-compatible store is RustFS, which
  speaks the same API.
- If Langfuse's OTel attribute mapping changes (the GenAI conventions are still in Development
  status), the smoke test (`make smoke`) is the first thing to fail.
