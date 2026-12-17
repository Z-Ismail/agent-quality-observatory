# 0002. Redact and sample in the collector, not in the apps

- Status: accepted
- Date: 2026-12-17

## Context

Prompts and answers carry user text, which can include names, emails, card numbers and bank
details. Not every run needs storing, but the interesting ones (errors, low confidence, rejected
answers) always do, and that can only be known once a run has finished.

## Options considered

1. **Redact and sample in each app.** Every tenant re-implements the same rules, and head sampling
   in an SDK decides before the run's outcome is known.
2. **Redact and tail-sample in an OpenTelemetry Collector.** One place for the rules, applied to
   every tenant; tail sampling sees the whole trace before deciding.
3. **Store everything, redact at read time.** Raw personal data would sit in storage.

## Decision

The collector masks personal data in attribute values with the redaction processor, then a tail
sampler keeps every error, low-confidence and rejected run plus a fixed share of the rest. Span
metrics are computed after redaction but before sampling, so rates and latencies count every run.

## Consequences

- Apps stay simple and only need to set `observatory.confidence` and `observatory.outcome`.
- Regex masking is one line of defence, not a guarantee; it can miss formats it doesn't know and
  can mask harmless text that looks like a card number. The tests list what is and isn't masked.
- Tail sampling holds traces in memory for `decision_wait` (15 s), so a collector crash loses
  those traces. The apps carry on regardless (ADR 0003).
- Scoring a sample introduces sampling bias in quality estimates: always-kept traces are
  over-represented. Estimates must weight by sampling policy (handled in milestone 4).
