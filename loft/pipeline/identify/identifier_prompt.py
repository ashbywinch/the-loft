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
    def load(cls) -> str:
        """The prompt text, failing loudly on a missing or malformed file."""
        raw = json.loads(cls._PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{cls._PATH.name} must hold a JSON object")
        value = raw.get("system")
        if not isinstance(value, str) or not value:
            raise ValueError(f"{cls._PATH.name} is missing the prompt field 'system'")
        return value
