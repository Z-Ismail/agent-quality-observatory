# Architecture

Diagrams are Mermaid, so they render on GitHub and stay next to the code they describe.

## Context

```mermaid
flowchart LR
    eng([Engineer shipping a prompt or model change])
    rev([Reviewer labelling runs])
    subgraph tenants[Tenant agents]
        pt[PipeTrace<br/>pipeline incident agent]
        nx[nexus<br/>finance analyst agent]
    end
    obs[[Agent quality observatory]]
    llm[(Ollama<br/>local models)]
    haiku[(Claude Haiku<br/>calibration only)]

    pt -- OTLP traces --> obs
    nx -- OTLP traces --> obs
    pt -. model calls .-> llm
    nx -. model calls .-> llm
    obs -- bulk judging --> llm
    obs -- capped calibration calls --> haiku
    rev -- labels --> obs
    obs -- alerts, release gate --> eng
```

## Containers

```mermaid
flowchart LR
    apps[PipeTrace and nexus<br/>OpenTelemetry SDK, fail-open]
    subgraph collector[OpenTelemetry Collector]
        direction TB
        recv[OTLP receiver] --> red[PII redaction] --> fan{ }
        fan --> sm[span metrics]
        fan --> ts[tail sampling<br/>errors, low confidence,<br/>rejected, 25% of rest]
    end
    subgraph langfuse[Langfuse, self-hosted]
        web[web + OTLP endpoint] --- worker[worker]
        web --- pg[(Postgres)]
        web --- ch[(ClickHouse)]
        web --- s3[(RustFS, S3 API)]
        web --- rd[(Redis)]
    end
    prom[(Prometheus)] --> graf[Grafana]
    evals[Evaluators and<br/>regression detector<br/>milestones 3-4]

    apps -- OTLP --> recv
    ts -- OTLP/HTTP --> web
    sm --> prom
    evals -- read traces, write scores --> web
    evals -- quality metrics --> prom
```

What is built so far is listed in the README's status section.
