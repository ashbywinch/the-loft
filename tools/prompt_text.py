"""The shared prompt text, loaded from the Worker's JSON prompt data.

Both the Python pipeline and the Worker's TypeScript port read these files:
the text has one home and the two implementations cannot drift apart.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


def _prompt_field(path: Path, key: str) -> str:
    """One required string field from a shared prompt file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must hold a JSON object")
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{path.name} is missing the prompt field {key!r}")
    return value


@dataclass(frozen=True)
class PromptTexts:
    """The investigator's and identifier's prompts, read from the shared files."""

    _REPO_ROOT = Path(__file__).resolve().parent.parent
    _REVIEW_PROMPT_FILE = _REPO_ROOT / "worker" / "src" / "review" / "prompt_text.json"
    _IDENTIFIER_PROMPT_FILE = _REPO_ROOT / "worker" / "src" / "identify" / "identifier_prompt.json"

    review_system: str
    review_verdict: str
    review_tools: str
    identifier_system: str

    @classmethod
    def load(cls, *, review_file: Path | None = None, identify_file: Path | None = None) -> PromptTexts:
        review_path = review_file or cls._REVIEW_PROMPT_FILE
        identify_path = identify_file or cls._IDENTIFIER_PROMPT_FILE
        return cls(
            review_system=_prompt_field(review_path, "system"),
            review_verdict=_prompt_field(review_path, "verdict"),
            review_tools=_prompt_field(review_path, "tools"),
            identifier_system=_prompt_field(identify_path, "system"),
        )
