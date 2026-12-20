"""The identification prompt, loaded from the shared Worker JSON file.

Both the Python pipeline and the Worker's TypeScript port read the same
file, so the prompt text has one home and the two implementations cannot
drift apart.
"""

from __future__ import annotations

import json
from pathlib import Path


class IdentifierPrompt:
    """The identifier's system prompt, read once from the shared JSON."""

    _PATH = Path(__file__).resolve().parents[3] / "worker" / "src" / "identify" / "identifier_prompt.json"

    @classmethod
    def load(cls, path: Path | None = None) -> str:
        """The prompt text, failing loudly on a missing or malformed file."""
        target = path or cls._PATH
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{target.name} must hold a JSON object")
        value = raw.get("system")
        if not isinstance(value, str) or not value:
            raise ValueError(f"{target.name} is missing the prompt field 'system'")
        return value
