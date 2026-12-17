# One command up, one command down.
PROFILES ?=
COMPOSE := docker compose $(foreach p,$(PROFILES),--profile $(p))
OTELCOL := otel/opentelemetry-collector-contrib:0.160.0

.PHONY: env up down nuke smoke test lint check validate ps logs

env:                ## create .env with random secrets (keeps existing values)
	uv run observatory env

up: env             ## start the stack and wait until it is healthy
	$(COMPOSE) up -d --wait
	@echo "Langfuse  http://localhost:$$(grep ^LANGFUSE_PORT .env | cut -d= -f2)"
	@echo "Grafana   http://localhost:$$(grep ^GRAFANA_PORT .env | cut -d= -f2)"

down:               ## stop the stack, keep its data
	$(COMPOSE) down

nuke:               ## stop the stack and delete its data volumes
	$(COMPOSE) down --volumes

smoke:              ## send a synthetic run end to end and check it arrived, redacted
	uv run observatory smoke

test:               ## unit tests (no stack needed)
	uv run pytest

lint:
	uv run ruff check .
	uv run mypy

validate:           ## check the compose file and the collector config
	uv run observatory env
	docker compose config --quiet
	docker run --rm -v $(CURDIR)/otel/collector.yaml:/c.yaml:ro \
	  -e LANGFUSE_OTLP_ENDPOINT=http://langfuse -e LANGFUSE_SECRET_KEY=x \
	  -e LANGFUSE_PROJECT_ID=x -e SAMPLE_PERCENT=25 -e LOW_CONFIDENCE_BELOW=0.6 \
	  $(OTELCOL) validate --config=/c.yaml

check: lint test validate

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100
