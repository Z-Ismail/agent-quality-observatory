# 0004. Local models for bulk traffic and judging; a paid model only for calibration

- Status: accepted
- Date: 2026-12-17

## Context

The project has a hard cap of £50 cloud spend across all case studies, with about £10 set aside
for this one. Generating enough agent runs to measure regressions, and judging every sampled run,
would cost far more than that on a paid API.

## Options considered

1. **Paid API for everything.** Best quality, but the budget would run out in the first
   regression experiment.
2. **Local models through Ollama for everything.** Free, but there is no way to know whether a
   small local judge agrees with a stronger one.
3. **Local models for bulk traffic and judging; a small, capped number of paid calls** to compare
   the local judge with a stronger judge and with human labels.

## Decision

Option 3. Ollama serves the tenant agents' models for synthetic traffic and the bulk judges.
Claude Haiku is used only for the calibration comparison, with a hard spend cap in code.

## Consequences

- The agents' answer quality under a local model is lower than in production. That is fine: the
  system measures changes in quality, and planted regressions are relative to a baseline run on
  the same model.
- On a Mac, Ollama runs natively (Docker on macOS has no GPU access); on Linux and in CI it runs
  in the compose stack with `PROFILES=ollama`.
- Every paid call is logged with its cost, and the running total is in `benchmarks/spend.md`.
