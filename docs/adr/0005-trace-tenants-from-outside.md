# 0005 Trace tenants from outside, through a gateway

- Status: accepted
- Date: 17 Dec 2026

## Context

The first plan added OpenTelemetry spans inside PipeTrace and nexus. That works, but it puts
observatory code and a new dependency into two products, and the observatory then only works for
agents whose code it can change.

## Decision

The tenants stay untouched. A small gateway speaks the Anthropic Messages API, forwards each call
to Anthropic or to a local Ollama model, and builds GenAI spans from what passes through it: a
chat span per call, a tool span per tool call (from the `tool_use` in one response to the
`tool_result` in the next request), and an agent span per run (calls sharing a system prompt and
first message). The SDK's `ANTHROPIC_BASE_URL` is the only setting a tenant needs.

## Consequences

- Any agent built on the Anthropic SDK can be observed without a code change.
- Internal steps that never reach the model (graph nodes, rule-based shortcuts) are invisible.
  Runs are grouped by a heuristic, so two runs with an identical start that overlap in time merge.
- Ground truth for evaluation runs is joined afterwards from the tenant's own report, not written
  onto the trace by the tenant.
- The gateway is a new hop: it fails open for tracing, but if it is down the agent's calls fail.
  It is for evaluation and demo traffic, not for production paths.
