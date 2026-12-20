"""The shared prompt loaders read the JSON prompt files and reject malformed fields."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from loft.pipeline.identify.identifier import Identifier
from loft.pipeline.identify.identifier_prompt import IdentifierPrompt
from loft.pipeline.review import Investigation, review_prompt
from loft.pipeline.review.prompt import ReviewPrompts


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_review_and_identify_prompts_come_from_the_shared_texts() -> None:
    review = ReviewPrompts.load()
    prompt = review_prompt()
    assert prompt.system == review.system
    assert prompt.verdict == review.verdict
    assert review.tools == Investigation.TOOLS_DESC
    assert IdentifierPrompt.load() == Identifier.system
    assert review.system and review.verdict and review.tools and Identifier.system


def test_a_missing_prompt_field_fails_loudly(tmp_path: Path) -> None:
    review_path = _write(tmp_path / "prompt_text.json", {"system": "review system", "verdict": "review verdict"})
    with pytest.raises(ValueError, match="tools"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", {})
    with pytest.raises(ValueError, match="system"):
        IdentifierPrompt.load(identify_path)


@pytest.mark.parametrize("bad_value", ["", 7, None])
def test_a_prompt_field_must_be_a_nonempty_string(tmp_path: Path, bad_value: object) -> None:
    review_path = _write(
        tmp_path / "prompt_text.json",
        {"system": "review system", "verdict": "review verdict", "tools": bad_value},
    )
    with pytest.raises(ValueError, match="tools"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", {"system": bad_value})
    with pytest.raises(ValueError, match="system"):
        IdentifierPrompt.load(identify_path)


def test_a_non_object_prompt_file_fails_loudly(tmp_path: Path) -> None:
    review_path = _write(tmp_path / "prompt_text.json", [])
    with pytest.raises(ValueError, match="JSON object"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", [])
    with pytest.raises(ValueError, match="JSON object"):
        IdentifierPrompt.load(identify_path)
