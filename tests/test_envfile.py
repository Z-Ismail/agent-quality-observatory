from pathlib import Path

from observatory import envfile

TEMPLATE = """# comment
LANGFUSE_PORT=3300
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_ENCRYPTION_KEY=
POSTGRES_PASSWORD=
"""


def test_fills_empty_values_and_keeps_defaults() -> None:
    text, generated = envfile.render(TEMPLATE, {})
    values = envfile.parse(text)
    assert values["LANGFUSE_PORT"] == "3300"
    assert values["LANGFUSE_PUBLIC_KEY"].startswith("pk-lf-")
    assert values["LANGFUSE_SECRET_KEY"].startswith("sk-lf-")
    assert len(values["LANGFUSE_ENCRYPTION_KEY"]) == 64
    int(values["LANGFUSE_ENCRYPTION_KEY"], 16)  # hex, as Langfuse requires
    assert len(values["POSTGRES_PASSWORD"]) >= 24
    assert set(generated) == {"LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
                              "LANGFUSE_ENCRYPTION_KEY", "POSTGRES_PASSWORD"}
    assert text.startswith("# comment\n")


def test_never_rotates_existing_secrets(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(TEMPLATE)
    envfile.write_env(tmp_path)
    first = (tmp_path / ".env").read_text()
    assert envfile.write_env(tmp_path) == []
    assert (tmp_path / ".env").read_text() == first
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_new_template_keys_are_added(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(TEMPLATE)
    envfile.write_env(tmp_path)
    (tmp_path / ".env.example").write_text(TEMPLATE + "GRAFANA_PASSWORD=\n")
    assert envfile.write_env(tmp_path) == ["GRAFANA_PASSWORD"]
