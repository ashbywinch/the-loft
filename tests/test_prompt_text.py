"""The shared prompt loaders read the JSON prompt files and reject malformed fields."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from loft.pipeline.identify.identifier import Identifier
from loft.pipeline.identify.identifier_prompt import IdentifierPrompt, IdentifierPrompts
from loft.pipeline.prompt_text import fill_prompt
from loft.pipeline.review import Investigation, review_prompt
from loft.pipeline.review.prompt import ReviewPrompts


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _review_payload(**overrides: object) -> dict[str, object]:
    payload = dict(ReviewPrompts.load().__dict__)
    payload.update(overrides)
    return payload


def _identify_payload(**overrides: object) -> dict[str, object]:
    payload = dict(IdentifierPrompts.load().__dict__)
    payload.update(overrides)
    return payload


def test_review_and_identify_prompts_come_from_the_shared_texts() -> None:
    review = ReviewPrompts.load()
    identify = IdentifierPrompts.load()
    prompt = review_prompt()
    assert prompt.system == review.system
    assert prompt.verdict == review.verdict
    assert review.decisions == Investigation.DECISIONS
    assert review.tools == Investigation.TOOLS_DESC
    assert IdentifierPrompt.load() == identify.system == Identifier.system
    assert review.system and review.verdict and review.decisions and review.tools
    assert identify.system and identify.document_line and identify.knowledge_person


def test_a_missing_prompt_field_fails_loudly(tmp_path: Path) -> None:
    review_path = _write(tmp_path / "prompt_text.json", _review_payload(tools=None))
    with pytest.raises(ValueError, match="tools"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", _identify_payload(system=None))
    with pytest.raises(ValueError, match="system"):
        IdentifierPrompt.load(identify_path)


def test_a_missing_decisions_field_fails_loudly(tmp_path: Path) -> None:
    review_path = _write(tmp_path / "prompt_text.json", _review_payload(decisions=None))
    with pytest.raises(ValueError, match="decisions"):
        ReviewPrompts.load(review_path)


@pytest.mark.parametrize("bad_value", ["", 7, None])
def test_a_prompt_field_must_be_a_nonempty_string(tmp_path: Path, bad_value: object) -> None:
    review_path = _write(tmp_path / "prompt_text.json", _review_payload(tools=bad_value))
    with pytest.raises(ValueError, match="tools"):
        ReviewPrompts.load(review_path)
    review_path = _write(tmp_path / "prompt_text.json", _review_payload(decisions=bad_value))
    with pytest.raises(ValueError, match="decisions"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", _identify_payload(system=bad_value))
    with pytest.raises(ValueError, match="system"):
        IdentifierPrompt.load(identify_path)


@pytest.mark.parametrize(
    ("filename", "loader", "keys"),
    [
        ("prompt_text.json", ReviewPrompts, ("system", "verdict", "tools", "decisions", "warn_empty_deliberation")),
        (
            "identifier_prompt.json",
            IdentifierPrompts,
            ("system", "document_line", "receipt_pending", "basis_by"),
        ),
    ],
)
def test_every_shared_prompt_field_is_loaded_required_and_typed(
    tmp_path: Path,
    filename: str,
    loader: type[ReviewPrompts] | type[IdentifierPrompts],
    keys: tuple[str, ...],
) -> None:
    root = Path(__file__).resolve().parent.parent
    subdir = "review" if filename == "prompt_text.json" else "identify"
    raw = json.loads((root / "worker" / "src" / subdir / filename).read_text(encoding="utf-8"))
    loaded = loader.load()
    assert set(vars(loaded)) == set(raw)
    for key in keys:
        assert str(getattr(loaded, key)) == raw[key]
    for key in raw:
        missing = dict(raw)
        del missing[key]
        with pytest.raises(ValueError, match=key):
            loader.load(_write(tmp_path / filename, missing))
        malformed = {**raw, key: 7}
        with pytest.raises(ValueError, match=key):
            loader.load(_write(tmp_path / filename, malformed))


def test_a_non_object_prompt_file_fails_loudly(tmp_path: Path) -> None:
    review_path = _write(tmp_path / "prompt_text.json", [])
    with pytest.raises(ValueError, match="JSON object"):
        ReviewPrompts.load(review_path)
    identify_path = _write(tmp_path / "identifier_prompt.json", [])
    with pytest.raises(ValueError, match="JSON object"):
        IdentifierPrompt.load(identify_path)


def test_a_missing_prompt_placeholder_fails_loudly() -> None:
    assert fill_prompt("Hello {name}", name="Alex") == "Hello Alex"
    with pytest.raises(ValueError, match="missing prompt placeholder 'name'"):
        fill_prompt("Hello {name}", who="Alex")
