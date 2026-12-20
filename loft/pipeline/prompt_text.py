"""The shared prompt text loaders and placeholder filling.

Prompt text lives once in the Worker's JSON prompt files; both the Python
passes and the TypeScript modules read those files. A template states its
dynamic parts as ``{name}`` placeholders, filled the same way in both
languages.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load_prompt_fields(path: Path, keys: tuple[str, ...]) -> dict[str, str]:
    """The required string fields of one shared prompt JSON file, failing
    loudly on a missing or malformed file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must hold a JSON object")
    fields: dict[str, str] = {}
    for key in keys:
        value = raw.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"{path.name} is missing the prompt field {key!r}")
        fields[key] = value
    return fields


def fill_prompt(template: str, **values: str) -> str:
    """One prompt template with its named placeholders filled."""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise ValueError(f"missing prompt placeholder {key!r}")
        return values[key]

    return _PLACEHOLDER.sub(replace, template)


@dataclass(frozen=True)
class IdentifierPrompts:
    """The identification pass's shared prompt and reply text."""

    _PATH = Path(__file__).resolve().parents[2] / "worker" / "src" / "identify" / "identifier_prompt.json"
    _FIELDS = (
        "system",
        "document_line",
        "standing_knowledge",
        "document_text",
        "knowledge_people",
        "knowledge_person",
        "knowledge_aliases",
        "knowledge_born",
        "knowledge_places",
        "knowledge_place",
        "knowledge_themes",
        "knowledge_theme",
        "knowledge_artifacts",
        "knowledge_artifact",
        "relation_mentioned",
        "place_mentioned",
        "receipt_already",
        "receipt_attested",
        "receipt_estimated",
        "receipt_delete",
        "receipt_pending",
        "default_guess",
        "identification_failed",
        "basis_by",
    )

    system: str
    document_line: str
    standing_knowledge: str
    document_text: str
    knowledge_people: str
    knowledge_person: str
    knowledge_aliases: str
    knowledge_born: str
    knowledge_places: str
    knowledge_place: str
    knowledge_themes: str
    knowledge_theme: str
    knowledge_artifacts: str
    knowledge_artifact: str
    relation_mentioned: str
    place_mentioned: str
    receipt_already: str
    receipt_attested: str
    receipt_estimated: str
    receipt_delete: str
    receipt_pending: str
    default_guess: str
    identification_failed: str
    basis_by: str

    @classmethod
    def load(cls, path: Path | None = None) -> IdentifierPrompts:
        """The prompt texts, failing loudly on a missing or malformed file."""
        target = path or cls._PATH
        return cls(**load_prompt_fields(target, cls._FIELDS))
