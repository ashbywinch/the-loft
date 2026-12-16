"""The shared prompt loader: it reads the JSON prompt files and rejects malformed fields."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.identify.identifier import Identifier
from tools.prompt_text import PromptTexts
from tools.review import Investigation, review_prompt


def _write_prompts(tmp_path: Path, review: object, identify: object) -> tuple[Path, Path]:
    review_path = tmp_path / "prompt_text.json"
    identify_path = tmp_path / "identifier_prompt.json"
    review_path.write_text(json.dumps(review), encoding="utf-8")
    identify_path.write_text(json.dumps(identify), encoding="utf-8")
    return review_path, identify_path


def test_review_and_identify_prompts_come_from_the_shared_texts() -> None:
    texts = PromptTexts.load()
    prompt = review_prompt()
    assert prompt.system == texts.review_system
    assert prompt.verdict == texts.review_verdict
    assert texts.review_tools == Investigation.TOOLS_DESC
    assert Identifier.system == texts.identifier_system
    assert texts.review_system and texts.review_verdict and texts.review_tools and texts.identifier_system


def test_a_missing_prompt_field_fails_loudly(tmp_path: Path) -> None:
    review_path, identify_path = _write_prompts(
        tmp_path,
        {"system": "review system", "verdict": "review verdict"},
        {"system": "identifier system"},
    )
    with pytest.raises(ValueError, match="tools"):
        PromptTexts.load(review_file=review_path, identify_file=identify_path)


@pytest.mark.parametrize("bad_value", ["", 7, None])
def test_a_prompt_field_must_be_a_nonempty_string(tmp_path: Path, bad_value: object) -> None:
    review_path, identify_path = _write_prompts(
        tmp_path,
        {"system": "review system", "verdict": "review verdict", "tools": bad_value},
        {"system": "identifier system"},
    )
    with pytest.raises(ValueError, match="tools"):
        PromptTexts.load(review_file=review_path, identify_file=identify_path)


def test_a_non_object_prompt_file_fails_loudly(tmp_path: Path) -> None:
    review_path, identify_path = _write_prompts(tmp_path, [], {"system": "identifier system"})
    with pytest.raises(ValueError, match="JSON object"):
        PromptTexts.load(review_file=review_path, identify_file=identify_path)
