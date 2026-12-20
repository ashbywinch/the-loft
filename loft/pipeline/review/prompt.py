"""The review prompts, loaded from the shared Worker JSON file.

Both the Python pipeline and the Worker's TypeScript port read the same file,
so the prompt text has one home and the two implementations cannot drift
apart.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ReviewPrompts:
    """The investigator's system prompt, verdict schema and tool description."""

    _PATH = Path(__file__).resolve().parents[3] / "worker" / "src" / "review" / "prompt_text.json"

    system: str
    verdict: str
    tools: str

    @classmethod
    def load(cls, path: Path | None = None) -> ReviewPrompts:
        """The prompt texts, failing loudly on a missing or malformed file."""
        target = path or cls._PATH
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{target.name} must hold a JSON object")
        fields: dict[str, str] = {}
        for key in ("system", "verdict", "tools"):
            value = raw.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{target.name} is missing the prompt field {key!r}")
            fields[key] = value
        return cls(system=fields["system"], verdict=fields["verdict"], tools=fields["tools"])
