"""Checks on otel/collector.yaml that don't need the collector running.

The PII patterns are Go RE2 expressions; the ones used here are also valid Python regexes with the
same meaning, so they can be tested directly. `make validate` checks the whole file with the
real collector binary.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

CONFIG: dict[str, Any] = yaml.safe_load(
    (Path(__file__).parent.parent / "otel" / "collector.yaml").read_text())
REDACTION = CONFIG["processors"]["redaction/pii"]
PATTERNS = [re.compile(p) for p in REDACTION["blocked_values"]]


def masked(text: str) -> str:
    for p in PATTERNS:
        text = p.sub("****", text)
    return text


@pytest.mark.parametrize("pii", [
    "jane.doe@example.com",
    "4111 1111 1111 1111",
    "4111-1111-1111-1111",
    "GB29 NWBK 6016 1331 9268 19",
    "sort code 12-34-56",
    "07700 900123",
    "+44 7700 900123",
    "AB 12 34 56 C",
])
def test_personal_data_is_masked(pii: str) -> None:
    out = masked(f"Customer said: {pii}. Please help.")
    assert pii not in out
    assert "****" in out


@pytest.mark.parametrize("text", [
    "Cash fell by £12,400 in week 3",
    "Invoice INV-2026-0042 is 14 days overdue",
    "stg_orders: missing column customer_id",
    "Run took 1834 ms",
    "2026-12-17",
])
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert masked(text) == text


def test_token_counts_and_models_are_never_redacted() -> None:
    ignored = [re.compile(p) for p in REDACTION["ignored_key_patterns"]]
    for key in ["gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                "gen_ai.request.model", "observatory.confidence"]:
        assert any(p.fullmatch(key) for p in ignored), key
    for key in ["gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.prompt"]:
        assert not any(p.fullmatch(key) for p in ignored), key


def test_spans_are_redacted_before_metrics_and_storage() -> None:
    pipelines = CONFIG["service"]["pipelines"]
    ingest = pipelines["traces/ingest"]
    assert ingest["processors"] == ["memory_limiter", "redaction/pii"]
    assert set(ingest["exporters"]) == {"span_metrics", "forward"}
    assert pipelines["traces/store"]["receivers"] == ["forward"]
    assert "tail_sampling" in pipelines["traces/store"]["processors"]


def test_sampling_keeps_errors_and_low_confidence() -> None:
    names = [p["name"] for p in CONFIG["processors"]["tail_sampling"]["policies"]]
    assert {"keep-errors", "keep-low-confidence", "keep-rejected-answers",
            "keep-forced"} <= set(names)
