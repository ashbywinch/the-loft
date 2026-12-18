"""tools/vlm.py — the vision-model seam: the context the transcription
reads with, and the self-report flag pass (user-approved: the
transcription model's own doubt is the flag source)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

import loft.pipeline.model.vlm as vlm
from loft.pipeline.model.ai_client import AIClient
from loft.pipeline.model.config import ModelConfig
from loft.pipeline.model.token_usage import TokenUsage
from loft.pipeline.model.unsure_word import UnsureWord
from loft.pipeline.model.vlm import (
    VlmError,
    VlmOptions,
    extract_json,
    selfreport_words,
)
from loft.pipeline.model.vlm_answer import VlmAnswer


class TestTranscriptionSystemWithContext:
    def test_base_verbatim_discipline(self) -> None:
        system = VlmOptions.transcription_system_with_context()
        assert "verbatim" in system
        assert "nothing added, nothing removed" in system

    def test_context_rides_the_prompt(self) -> None:
        system = VlmOptions.transcription_system_with_context(
            people=["Alex Hale"], places=["Kensington Gore"], label="First pile", previous_page="Chère Maman."
        )
        assert "Alex Hale" in system
        assert "Kensington Gore" in system
        assert "First pile" in system
        assert "Chère Maman." in system

    def test_no_optional_parts(self) -> None:
        # an empty places list still names it explicitly ("none") so the
        # model knows the absence is deliberate
        system = VlmOptions.transcription_system_with_context(people=["Alex"], places=[], label=None)
        assert "Known places: none" in system


class TestExtractJson:
    def test_plain(self) -> None:
        assert extract_json('{"unsure": [{"line": 1, "word": "x"}]}') == {"unsure": [{"line": 1, "word": "x"}]}

    def test_code_fence(self) -> None:
        # the probe's model wrapped its answer in a fence — tolerate it
        assert extract_json('```json\n{"unsure": []}\n```') == {"unsure": []}

    def test_trailing_prose(self) -> None:
        assert extract_json('Here you go:\n{"unsure": []}\nHope that helps') == {"unsure": []}

    def test_garbage_raises(self) -> None:
        with pytest.raises(VlmError):
            extract_json("I could not read the page at all")


class TestSelfreportWords:
    def test_validates_and_returns_the_unsure_list(self) -> None:
        def fake(image, *, system, user_text):
            assert "line one\n2| line two" in user_text  # the guess is numbered for citing
            assert "known family people" in system.lower() or "known people" in system.lower()
            return VlmAnswer(
                json.dumps({"unsure": [{"line": 2, "word": "doubtful"}, {"line": 1, "word": "one"}]}), TokenUsage()
            )

        result = selfreport_words(
            __import__("pathlib").Path("p.jpg"),
            "line one\nline two",
            people=["Alex"],
            transcribe=fake,
        )
        assert result == [UnsureWord(2, "doubtful"), UnsureWord(1, "one")]

    def test_junk_entries_dropped(self) -> None:
        def fake(image, *, system, user_text):
            return VlmAnswer(
                json.dumps({"unsure": [{"line": "x", "word": "bad"}, {"line": 3, "word": ""}, {"word": "no-line"}]}),
                TokenUsage(),
            )

        result = selfreport_words(__import__("pathlib").Path("p.jpg"), "one\ntwo\nthree", transcribe=fake)
        assert result == []

    def test_a_failed_selfreport_is_retried_then_carried(self) -> None:
        """The second pass either runs or the page carries no flags (user,
        2026-10-26): one retry after a failure; a second failure returns an
        empty list rather than raising, because no flag is not a claim of
        certainty and a lost self-report must not lose the page."""
        calls: list[int] = []

        def flaky(image, *, system, user_text):
            calls.append(1)
            if len(calls) == 1:
                raise VlmError("first attempt died")
            return VlmAnswer(json.dumps({"unsure": [{"line": 1, "word": "fiist"}]}), TokenUsage())

        retried = selfreport_words(__import__("pathlib").Path("p.jpg"), "fiist line", transcribe=flaky)
        assert retried == [UnsureWord(1, "fiist")]
        assert len(calls) == 2  # one retry

        def dead(image, *, system, user_text):
            raise VlmError("always dies")

        assert selfreport_words(__import__("pathlib").Path("p.jpg"), "a line", transcribe=dead) == []


class TestParseTranscriptionResponse:
    def test_json_with_boxes(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps(
            {
                "lines": [
                    {"text": "piano-practising facilities. At the", "box": [219, 496, 760, 526]},
                    {"text": "moment it looks awfully complicated,", "box": [234, 513, 733, 543]},
                ]
            }
        )
        reading = parse_transcription_response(text)
        assert reading.text == "piano-practising facilities. At the\nmoment it looks awfully complicated,"
        assert reading.boxes == {0: [219.0, 496.0, 760.0, 526.0], 1: [234.0, 513.0, 733.0, 543.0]}

    def test_fence_and_prose_tolerated(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        text = '```json\n{"lines": [{"text": "line one", "box": [1, 2, 3, 4]}]}\n```\nHope that helps'
        reading = parse_transcription_response(text)
        assert reading.text == "line one"
        assert reading.boxes == {0: [1.0, 2.0, 3.0, 4.0]}

    def test_plain_text_falls_back(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        reading = parse_transcription_response("Chère Maman.\nline two")
        assert reading.text == "Chère Maman.\nline two"
        assert reading.boxes is None  # no geometry — the detector association fills it

    def test_blank_lines_skipped_keep_indexes_aligned(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps(
            {
                "lines": [
                    {"text": "first", "box": [0, 0, 10, 10]},
                    {"text": "", "box": [0, 0, 10, 10]},  # blank — the .txt split skips it too
                    {"text": "third", "box": [20, 20, 30, 30]},
                ]
            }
        )
        reading = parse_transcription_response(text)
        assert reading.text == "first\nthird"
        assert reading.boxes == {0: [0.0, 0.0, 10.0, 10.0], 1: [20.0, 20.0, 30.0, 30.0]}

    def test_boxed_lines_pair_each_box_with_its_own_text(self) -> None:
        """The text/box pairing is the transcription's own: a line the model
        measured no usable box for is absent, and every returned pair is a real
        line — the caller never splits the text and never computes an index that
        could point past it."""
        from loft.pipeline.model.transcription import TranscribedLine
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps(
            {
                "lines": [
                    {"text": "first", "box": [0, 0, 10, 10]},
                    {"text": "unmeasured"},
                    {"text": "third", "box": [20, 20, 30, 30]},
                ]
            }
        )
        reading = parse_transcription_response(text)
        assert reading.boxed_lines() == [
            TranscribedLine(text="first", box=[0.0, 0.0, 10.0, 10.0]),
            TranscribedLine(text="third", box=[20.0, 20.0, 30.0, 30.0]),
        ]

    def test_missing_or_bad_boxes_dropped_geometry(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps({"lines": [{"text": "no box"}, {"text": "bad box", "box": "x"}]})
        reading = parse_transcription_response(text)
        assert reading.text == "no box\nbad box"
        assert reading.boxes is None

    def test_garbage_is_plain_text(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        reading = parse_transcription_response("I could not read the page")
        assert reading.text == "I could not read the page"
        assert reading.boxes is None

    def test_an_answer_that_does_not_fit_the_structure_has_no_failing_arm(self) -> None:
        """The parse returns a Transcription for every answer (its docstring):
        JSON in the wrong shape is a reading without boxes, never a raise — so
        a caller cannot be handed a failure it mistakes for a read."""
        from loft.pipeline.model.vlm import parse_transcription_response

        wrong_shape = json.dumps({"lines": ["not an entry"]})
        reading = parse_transcription_response(wrong_shape)
        assert reading.text == wrong_shape  # the plain-text fallback
        assert reading.boxes is None

    def test_collapsed_bottom_boxes_dropped(self) -> None:
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps(
            {
                "lines": [
                    {"text": "normal line", "box": [10, 10, 900, 100]},  # height 90
                    {"text": "another", "box": [10, 110, 900, 200]},  # height 90
                    {"text": "bottom collapsed", "box": [10, 998, 900, 1000]},  # the 2px sliver
                ]
            }
        )
        reading = parse_transcription_response(text)
        assert reading.text == "normal line\nanother\nbottom collapsed"
        # the sliver is < a third of the median height — dropped, the line
        # falls back to the detector's association
        assert reading.boxes == {0: [10.0, 10.0, 900.0, 100.0], 1: [10.0, 110.0, 900.0, 200.0]}

    def test_zero_area_boxes_dropped(self) -> None:
        """A box with no area is not a measurement: a zero-width box would make
        `_is_vertical` read `height > 0` and call upright text vertical. The
        transcription keeps only boxes that enclose area, so no reader has to
        guard against the degenerate shape."""
        from loft.pipeline.model.vlm import parse_transcription_response

        text = json.dumps(
            {
                "lines": [
                    {"text": "a real line", "box": [10, 10, 900, 100]},
                    {"text": "a zero-width sliver", "box": [500, 200, 500, 400]},
                    {"text": "a reversed box", "box": [900, 500, 100, 600]},
                ]
            }
        )
        reading = parse_transcription_response(text)
        assert reading.text == "a real line\na zero-width sliver\na reversed box"
        assert reading.boxes == {0: [10.0, 10.0, 900.0, 100.0]}


class TestTranscriptionProblem:
    """Why a transcription response cannot build a layout — the retry
    ladder's decision: empty content and truncated JSON are
    both the reasoning budget eating the completion."""

    def test_plain_text_has_no_problem(self) -> None:
        from loft.pipeline.model.vlm import transcription_problem

        assert transcription_problem("Dear Mum,\nI hope you are well.") is None

    def test_blank_is_a_problem(self) -> None:
        from loft.pipeline.model.vlm import transcription_problem

        assert transcription_problem("") is not None
        assert transcription_problem("   \n  ") is not None

    def test_json_in_the_requested_structure_is_fine(self) -> None:
        from loft.pipeline.model.vlm import transcription_problem

        text = '{"lines": [{"text": "line one", "box": [0, 0, 1000, 100]}]}'
        assert transcription_problem(text) is None

    def test_unparseable_json_echo_is_a_problem(self) -> None:
        # the observed refusal: '{"lines": [{"text": ' as the whole first
        # line — the model wrote the format instead of transcribing
        from loft.pipeline.model.vlm import transcription_problem

        assert transcription_problem('{"lines": [{"text": "unterminated') is not None

    def test_json_without_the_lines_structure_is_a_problem(self) -> None:
        from loft.pipeline.model.vlm import transcription_problem

        assert transcription_problem('{"error": "cannot read"}') is not None


class TestPlainTranscriptionFormat:
    """The no-boxes prompt variant: the ink-column pipeline
    measures geometry from the rec's ink; asking this pipeline's model
    for JSON boxes costs tokens (the budget the reasoning eats) and hands
    it a structure to fail mid-echoing."""

    def test_plain_variant_requests_plain_text(self) -> None:

        system = VlmOptions.transcription_system_with_context(request_boxes=False)
        assert "plain text" in system
        assert '"lines"' not in system
        assert "NORMALIZED" not in system

    def test_plain_variant_keeps_the_reading_discipline(self) -> None:

        system = VlmOptions.transcription_system_with_context(
            request_boxes=False, people=["Alex Hale"], label="First pile"
        )
        assert "verbatim" in system
        assert "~~word~~" in system  # strike markers are content
        assert "Alex Hale" in system  # context still rides along

    def test_default_still_requests_boxes(self) -> None:
        from loft.pipeline.model.vlm import VlmOptions

        # every existing caller keeps today's behaviour
        assert '"lines"' in VlmOptions.SYSTEM
        assert '"lines"' in VlmOptions.transcription_system_with_context()


class TestVlmOptions:
    """The bare options are the crop read's defaults (the eval's ``run``
    takes them when it is given none), and an unnamed base URL is the
    gateway's — never an empty endpoint."""

    def test_bare_options_are_the_crop_reads_defaults(self) -> None:
        options = VlmOptions()
        assert options.model == ModelConfig.CHAT_MODEL
        assert options.endpoint == AIClient.DEFAULT_BASE_URL
        assert options.api_key is None

    def test_a_stated_base_url_is_the_endpoint(self) -> None:
        assert VlmOptions(base_url="https://openrouter.ai/api/v1").endpoint == "https://openrouter.ai/api/v1"

    def test_an_empty_base_url_falls_back_to_the_gateway(self) -> None:
        # "" means no endpoint named, exactly as None does (the client's own
        # rule) — a caller that resolves an absent flag to "" still reaches it
        assert VlmOptions(base_url="").endpoint == AIClient.DEFAULT_BASE_URL

    def test_a_blank_model_is_refused(self) -> None:
        # a read with no model has nothing to call: the value cannot be built,
        # so no caller can name a trial (or an output file) after nothing
        with pytest.raises(ValueError, match="needs a model"):
            VlmOptions(model="")
        with pytest.raises(ValueError, match="needs a model"):
            VlmOptions(model="   ")

    def test_the_model_slug_names_the_trials_files(self) -> None:
        """The experiments save one reading per model, so the model's name is
        the file's own part; a name that reduces to nothing cannot name a file."""
        assert VlmOptions(model="z-ai/glm-4.6v").model_slug == "z-ai-glm-4.6v"
        assert VlmOptions(model="openai/gpt@2026").model_slug == "openai-gpt2026"
        unnamed = VlmOptions(model="@")
        with pytest.raises(ValueError, match="names no output file"):
            _ = unnamed.model_slug


class TestTranscribeWithFallbacks:
    """The escalation ladder: each variant is one transcribe_image_vlm
    call spec; the first usable response wins; reasons print to stderr;
    an all-unusable run returns the LAST response (the gates refuse it)
    while an all-error run re-raises."""

    def test_first_usable_response_wins(self, monkeypatch) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        responses = [
            VlmAnswer("good text", TokenUsage(total_tokens=10)),
            VlmAnswer("never reached", TokenUsage(total_tokens=99)),
        ]
        calls: list[dict] = []

        def fake(image, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

        answer = transcribe_with_fallbacks(
            Path("x.png"), [VlmOptions(model="a"), VlmOptions(model="b")], transcribe=fake
        )
        assert answer.answer == "good text"
        assert answer.usage.total_tokens == 10
        assert len(calls) == 1

    def test_unusable_response_falls_through_to_the_next_variant(self, monkeypatch) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        responses = [
            VlmAnswer('{"lines": [{"text": "unterminated', TokenUsage(total_tokens=10)),
            VlmAnswer("good text", TokenUsage(total_tokens=20)),
        ]
        calls: list[dict] = []

        def fake(image, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

        answer = transcribe_with_fallbacks(
            Path("x.png"), [VlmOptions(model="a"), VlmOptions(model="a")], transcribe=fake
        )
        assert answer.answer == "good text"
        assert len(calls) == 2

    def test_call_error_falls_through_to_the_next_variant(self, monkeypatch) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        calls: list[dict] = []

        def fake(image, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("vision model returned empty content")
            return VlmAnswer("recovered", TokenUsage(total_tokens=5))

        answer = transcribe_with_fallbacks(
            Path("x.png"), [VlmOptions(model="a"), VlmOptions(model="a")], transcribe=fake
        )
        assert answer.answer == "recovered"

    def test_all_attempts_error_reraises_the_last(self) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        def fake(image, **kwargs):
            raise RuntimeError("timeout")

        with pytest.raises(RuntimeError):
            transcribe_with_fallbacks(Path("x.png"), [VlmOptions(model="a"), VlmOptions(model="b")], transcribe=fake)

    def test_all_unusable_returns_the_last_response_for_the_gates(self, monkeypatch) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        blob = '{"lines": [{"text": "unterminated'
        responses = [VlmAnswer(blob, TokenUsage(total_tokens=10)), VlmAnswer(blob, TokenUsage(total_tokens=20))]
        calls: list[dict] = []

        def fake(image, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

        answer = transcribe_with_fallbacks(
            Path("x.png"), [VlmOptions(model="a"), VlmOptions(model="b")], transcribe=fake
        )
        assert answer.answer == blob
        assert answer.usage.total_tokens == 30  # honest cost: both attempts

    def test_each_attempt_reason_is_logged(self, monkeypatch, capsys) -> None:
        from loft.pipeline.model.vlm import transcribe_with_fallbacks

        responses = [VlmAnswer("", TokenUsage(total_tokens=1)), VlmAnswer("good", TokenUsage(total_tokens=2))]
        calls: list[dict] = []

        def fake(image, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

        transcribe_with_fallbacks(Path("page.png"), [VlmOptions(model="a"), VlmOptions(model="a")], transcribe=fake)
        err = capsys.readouterr().err
        assert "attempt 1/2" in err
        assert "page.png" in err


class _BytesResponse:
    """The urlopen context-manager shim returning fixed bytes."""

    def __init__(self, body: bytes) -> None:
        self._body = body
        self.status = 200
        self.headers: dict[str, str] = {}

    def __enter__(self) -> _BytesResponse:
        return self

    def __exit__(self, *a: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class TestUnreadableBody:
    """A 200 with no JSON is the endpoint failing, not a transcription."""

    def test_a_blank_body_is_a_vlm_error_naming_the_status(self, tmp_path: Path) -> None:
        def fake_urlopen(request, timeout=None):
            return _BytesResponse(b"  \n ")

        with pytest.raises(vlm.VlmError, match="no JSON"):
            vlm.transcribe_image_vlm(
                TestThinkingDisabled._png(tmp_path),
                model="dynamic/fallback2",
                base_url="http://x/v1",
                api_key="k",
                urlopen=fake_urlopen,
            )


class TestThinkingDisabled:
    """The transcription is an extraction task, not a judgment — thinking
    is disabled and a model that rejects the param gets one retry without
    it (the AIClient house pattern)."""

    @staticmethod
    def _png(tmp_path: Path) -> Path:
        p = tmp_path / "p.png"
        p.write_bytes(b"\x89PNG fake bytes")
        return p

    @staticmethod
    def _ok_body(content: str = "transcribed line") -> dict:
        return {
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 7},
        }

    def test_payload_disables_thinking(self, tmp_path: Path) -> None:
        captured: dict = {}

        body = json.dumps(TestThinkingDisabled._ok_body()).encode()

        def fake_urlopen(request, timeout=None):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return _BytesResponse(body)

        vlm.transcribe_image_vlm(
            self._png(tmp_path), model="dynamic/fallback2", base_url="http://x/v1", api_key="k", urlopen=fake_urlopen
        )
        # the wire field the gateway honours is the normalized reasoning
        # object; the Anthropic-style thinking object is silently ignored
        assert captured["payload"]["reasoning"] == {"enabled": False}

    def test_a_read_can_ask_for_the_trace(self, tmp_path: Path) -> None:
        """A read that must decide WHERE something goes can ask the model to
        think first; the trace rides the usage record so a wrong decision is
        diagnosable. The default stays off — extraction is not a judgment."""
        captured: dict = {}
        body = json.dumps(TestThinkingDisabled._ok_body()).encode()

        def fake_urlopen(request, timeout=None):  # noqa: ARG002 — the client's own call shape
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return _BytesResponse(body)

        options = vlm.VlmOptions(
            model="dynamic/fallback2",
            base_url="http://x/v1",
            api_key="k",
            reasoning=True,
            urlopen=fake_urlopen,
        )
        vlm.transcribe_images_vlm([self._png(tmp_path)], options=options)
        assert captured["payload"]["reasoning"] == {"enabled": True}

    def test_model_rejecting_the_param_gets_one_retry_without(self, tmp_path: Path) -> None:
        calls: list[dict] = []
        import urllib.error

        body = json.dumps(TestThinkingDisabled._ok_body()).encode()

        def fake_urlopen(request, timeout=None):  # noqa: ARG002 — timeout is the client's own call shape (_vision_post calls urlopen(request, timeout=…)), kept so a change to that call fails here; the double answers at once, so it is never read
            payload = json.loads(request.data.decode("utf-8"))
            calls.append(payload)
            if "reasoning" in payload:
                raise urllib.error.HTTPError(
                    request.full_url, 400, "bad", {}, io.BytesIO(b'{"error": "unknown field reasoning"}')
                )
            return _BytesResponse(body)

        answer = vlm.transcribe_image_vlm(
            self._png(tmp_path), model="dynamic/fallback2", base_url="http://x/v1", api_key="k", urlopen=fake_urlopen
        )
        assert answer.answer == "transcribed line"
        assert "reasoning" in calls[0]
        assert "reasoning" not in calls[1]

    def test_usage_carries_the_reasoning(self, tmp_path: Path) -> None:
        """The model's thinking is diagnosability data — reading the
        reasoning shows why boxes were fabricated ('since I can't see
        the image'). The usage carries it to the caller instead of
        dropping it at the parse."""
        body = TestThinkingDisabled._ok_body()
        body["choices"][0]["message"]["reasoning_content"] = "I cannot see the image, so I will estimate."

        def fake_urlopen(request, timeout=None):
            return _BytesResponse(json.dumps(body).encode())

        answer = vlm.transcribe_image_vlm(
            self._png(tmp_path),
            model="dynamic/fallback2",
            base_url="http://x/v1",
            api_key="k",
            urlopen=fake_urlopen,
        )
        assert answer.usage.reasoning == "I cannot see the image, so I will estimate."
