# 0003. Telemetry fails open

- Status: accepted
- Date: 2026-12-17

## Context

If the collector or Langfuse is down, slow or full, the agents must keep answering. Observability
that can break the product gets switched off, and then it observes nothing.

## Options considered

1. **Synchronous export.** Simple, and every span is delivered or the request fails. Unacceptable:
   the app's latency would include the collector's.
2. **Background batch export with bounded queues and short timeouts.** Spans may be dropped during
   an outage; the app is unaffected.
3. **Write spans to local disk and ship later.** No loss, but adds disk management to every app.

## Decision

Option 2, through `observatory.telemetry.setup_tracing`: a batch span processor with a bounded
queue (2,048 spans), a 2-second export timeout, and no retries inside the app. Instrumentation in
each tenant is off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

## Consequences

- A collector outage loses spans for its duration. A failure drill measures how many, and that
  the apps' error rate doesn't move.
- `tests/test_telemetry.py` checks that emitting spans with nothing listening stays fast.
