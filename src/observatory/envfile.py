"""Create .env from .env.example, filling empty secrets with random values.

Values already set in .env are kept, so running it twice never rotates a secret that the
stack's volumes depend on.
"""

from __future__ import annotations

import secrets
from pathlib import Path

# How each empty key is filled. Langfuse expects its API keys to carry these prefixes and the
# encryption key to be 32 bytes of hex.
GENERATORS = {
    "LANGFUSE_PUBLIC_KEY": lambda: "pk-lf-" + secrets.token_hex(16),
    "LANGFUSE_SECRET_KEY": lambda: "sk-lf-" + secrets.token_hex(16),
    "LANGFUSE_ENCRYPTION_KEY": lambda: secrets.token_hex(32),
}


def _random() -> str:
    return secrets.token_urlsafe(24)


def parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def render(template: str, existing: dict[str, str]) -> tuple[str, list[str]]:
    """Return the new .env text and the keys that were generated."""
    out: list[str] = []
    generated: list[str] = []
    for line in template.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            out.append(line)
            continue
        key, _, default = stripped.partition("=")
        key = key.strip()
        value = existing.get(key) or default.strip()
        if not value:
            value = GENERATORS.get(key, _random)()
            generated.append(key)
        out.append(f"{key}={value}")
    return "\n".join(out) + "\n", generated


def write_env(root: Path) -> list[str]:
    template = (root / ".env.example").read_text()
    target = root / ".env"
    existing = parse(target.read_text()) if target.exists() else {}
    text, generated = render(template, existing)
    target.write_text(text)
    target.chmod(0o600)
    return generated
