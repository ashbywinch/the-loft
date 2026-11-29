"""A vision-language transcription path — the "standard image model" side of
the cost/accuracy comparison against specialist OCR (Azure Document
Intelligence etc.).

Sends the page image to a multimodal chat model (the harness's opencode-go
vision role by default) with the verbatim-transcription discipline
(MULTI-DOC-IMPORT-PRD.md R10 / IMPORT-PRD Rule L): the document's own
words, nothing added, nothing removed. Returns the text and the token
usage (the cost measurement).

The specialist-vs-VLM question is empirical: VLMs see the whole page
(layout, callout boxes, mixed print/cursive) but benchmark ~3x worse on
pure handwriting CER; the numbers on the family's own pages decide.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar

from pipeline.model.ai_client import AIClient, find_api_key
from pipeline.model.chat_message import ChatMessage
from pipeline.model.chat_request import ChatRequest
from pipeline.model.chat_response import ChatResponse
from pipeline.model.config import ModelConfig
from pipeline.model.http_headers import HttpHeaders
from pipeline.model.image_content import ImageContent
from pipeline.model.orientation_report import OrientationReport
from pipeline.model.reasoning import Reasoning
from pipeline.model.text_content import TextContent
from pipeline.model.token_usage import TokenUsage
from pipeline.model.transcription import Transcription
from pipeline.model.unsure_word import UnsureWord
from pipeline.model.vlm_answer import VlmAnswer

logger = logging.getLogger(__name__)


class VlmError(RuntimeError):
    """A vision-model transcription failed."""


def parse_transcription_response(text: str) -> Transcription:
    """The vision model's transcription response — the JSON format the
    system prompt requests (lines with normalized boxes) or the plain-text
    format (a model that did not follow the instruction). The reading's
    text is the transcription lines joined with newlines (the .txt
    content), and its boxes are keyed by the line index in NORMALIZED
    0-1000 units (the layout pass converts to the image's pixels). Empty
    lines are skipped — the .txt's own split skips them too, so the
    indexes stay aligned. No boxes when the model returned no usable
    geometry (the pipeline falls back to the detector's association — the
    geometry must come from the model that can READ the cursive, not the
    rec engine that merges/misses its lines).

    Every answer yields a Transcription: the parse has no failing arm. A
    call that died is the caller's ``VlmError`` to raise, and an answer that
    does not fit the requested structure is a Transcription without boxes,
    not an exception — so a caller never has to guess which of the two it
    is holding."""
    try:
        data = extract_json(text)
    except VlmError:
        return Transcription(text.strip())
    return Transcription.from_payload(data, text.strip())


def transcription_problem(text: str) -> str | None:
    """Why this transcription response cannot build a layout — None when
    it can. The retry ladder's decision: the identical raw-JSON prefix in
    a second run, and empty content, are the same completion-budget
    failure; both are worth a re-read rather than letting the gates refuse
    the page on garbage. Usable: plain
    text, or JSON in the requested structure (parse_transcription_response
    extracts it). Unusable: blank, an unparseable JSON echo (the model
    wrote the requested format instead of transcribing), or parsed JSON
    without the "lines" structure."""
    if not text or not text.strip():
        return "empty response"
    try:
        data = extract_json(text)
    except VlmError:
        first = text.lstrip()[:1]
        if first in ("{", "["):
            return "unparseable JSON echo"
        return None  # plain text — the fine case
    if isinstance(data, dict) and isinstance(data.get("lines"), list):
        return None  # the model followed the requested structure
    return "JSON without the lines structure"


def transcribe_with_fallbacks(
    image: Path,
    variants: list[VlmOptions],
    *,
    usable: Callable[[str], bool] | None = None,
    transcribe: Callable[..., VlmAnswer] | None = None,
) -> VlmAnswer:
    """Try each call spec in order; return the first usable answer. Each
    variant is a VlmOptions — one rung of the ladder (model, system,
    max_tokens, ...). Unusable responses and call errors print their reason
    to stderr and fall through to the next variant. When every variant is
    exhausted: the LAST unusable response comes back (the gates refuse it
    downstream — never a silent drop) unless every attempt ERRORED, in
    which case the last exception re-raises. The returned usage sums every
    attempt's tokens — the honest cost."""
    usable = usable or (lambda text: transcription_problem(text) is None)
    # the injectable seam: the tests pass a fake instead of
    # monkeypatching the module attribute
    call = transcribe or transcribe_image_vlm
    last_error: Exception | None = None
    last_answer: VlmAnswer | None = None
    total_tokens = 0
    name = getattr(image, "name", str(image))
    for attempt, spec in enumerate(variants, start=1):
        try:
            answer = spec.run(call, image)
        # lucidlint: ignore broad-except the variant retry: every failure surfaces as VlmError
        except Exception as exc:
            last_error = exc
            print(f"vlm {name} attempt {attempt}/{len(variants)}: {exc}", file=sys.stderr)
            continue
        total_tokens += answer.usage.tokens
        problem = (
            None if usable(answer.answer) else (transcription_problem(answer.answer) or "failed the caller's checks")
        )
        if problem is None:
            return VlmAnswer(answer.answer, TokenUsage(total_tokens=total_tokens))
        last_answer = answer
        print(f"vlm {name} attempt {attempt}/{len(variants)} unusable ({problem}) — falling back", file=sys.stderr)
    if last_answer is None and last_error is not None:
        raise last_error
    assert last_answer is not None  # exhausted on unusable responses
    return VlmAnswer(last_answer.answer, TokenUsage(total_tokens=total_tokens))


# (model/system/user_text/base_url/api_key/timeout) — a parameter object would add a type for the one required argument
@dataclass(frozen=True)
class VlmOptions:
    """The vision readings' constructor config — which model, at which base
    URL, with which key and budgets — and the model's instruction set: the
    transcription rules and formats, the self-report and orientation prompts.
    One value travels, so a call takes two arguments however many knobs it has."""

    _READING_RULES: ClassVar[str] = (
        "You transcribe scanned family documents verbatim. Rules: the document's own "
        "words, nothing added, nothing removed — fix nothing, summarize nothing, invent "
        "nothing. Keep the line structure. For printed text and handwriting alike. "
        "Unreadable words: transcribe your best literal guess. "
        "Formatting that matters — keep the markers, they are content: a word the "
        "writer CROSSED OUT is marked ~~word~~ (double tildes either side); a word the "
        "writer UNDERLINED is marked ~word~ (single tildes either side, the in-house "
        "sibling of the strike convention — markdown has no standard underline). "
    )

    FORMAT_JSON: ClassVar[str] = (
        'Return ONLY JSON: {"lines": [{"text": "the line verbatim", "box": '
        "[x0, y0, x1, y1]}]} — one entry per line IN READING ORDER, top to bottom. "
        '"box" is the line\'s bounding box in NORMALIZED coordinates 0-1000 '
        "(fractions of the image's width and height, times 1000); it must enclose "
        "every glyph of that line, nothing else."
    )

    # The no-boxes format: the ink-column pipeline measures
    # geometry from the rec's ink, so its reads need no coordinates. Plain
    # text costs a fraction of the tokens — headroom the reasoning budget
    # was eating (empty content and truncated '{"lines": ...' echoes were
    # both completion-budget failures) — and gives the model no structure
    # to fail mid-echoing.
    FORMAT_PLAIN: ClassVar[str] = (
        "Return ONLY the transcription as plain text: one output line per line of "
        "the document, in reading order, top to bottom; skip blank lines. No "
        "coordinates, no JSON, no commentary — just the lines."
    )

    SYSTEM: ClassVar[str] = _READING_RULES + FORMAT_JSON

    _CODE_FENCE: ClassVar[str] = "```"  # the markdown fence the model sometimes wraps its JSON in

    _CODE_FENCE_LEN: ClassVar[int] = len(_CODE_FENCE)

    SELFREPORT_SYSTEM: ClassVar[str] = (
        "You transcribed a scanned handwritten letter. Below is your transcription, "
        "one line per numbered line. Mark the words you are LEAST sure about — where "
        "the handwriting was hard to read — AND any word that does not make sense in "
        "the context of the rest of the document: a word that reads oddly, breaks the "
        "sentence, or looks like a misreading is a great candidate (a transcription "
        "error often survives because the misread word still looks word-like). "
        "Context that helps: known family people: {people}. Known places: {places}. "
        'Return ONLY JSON: {{"unsure": [{{"line": <line number>, "word": "the '
        'word exactly as transcribed"}}]}}. If everything reads confidently, the '
        "list is short or empty."
    )

    ANGLE_PROMPT: ClassVar[str] = (
        "What is the rotation angle of the text in this image, in degrees "
        "clockwise from upright (0 = the text reads left-to-right with the "
        "image upright)? Reply with just the number."
    )

    _ORIENTATION_SYSTEM: ClassVar[str] = "You analyse document layouts precisely. Reply with the requested JSON only."

    _ORIENTATION_PROMPT: ClassVar[str] = (
        "This is a photo of a document page. A previous transcription read the text "
        "below, ONE LINE PER ENTRY. Some lines may run in a different direction to the "
        "page. For EVERY line, give its bounding box and its orientation relative to the "
        "image exactly as shown. If a line cannot be located, give box [0, 0, 0, 0]. "
        "Reply with JSON only: "
        '{"lines": [{"index": <the line number>, "box": [x0, y0, x1, y1], '
        '"degrees": 0|90|180|270}]} — box coordinates are 0-1000 fractions of the '
        "image width and height.\n\nThe transcription:\n"
    )

    _ORIENTATION_TRANSCRIBE_PROMPT: ClassVar[str] = (
        "This is a photo of a document page. Its text may run in more than one direction "
        "(for example a message upright and another block rotated 90 degrees). Transcribe ALL "
        "the text verbatim, ONE LINE PER ENTRY, and for every line give its bounding box and its "
        "orientation relative to the image exactly as shown. Reply with JSON only: "
        '{"lines": [{"index": 0, "text": "<one line>", "box": [x0, y0, x1, y1], "degrees": 0|90|180|270}], '
        '"orientation_hint": [{"region": "<short name>", "degrees": 0|90|180|270, '
        '"approx_box": [x0, y0, x1, y1]}]} — box coordinates are 0-1000 fractions of the '
        "image width and height."
    )

    @classmethod
    def transcription_system_with_context(
        cls,
        *,
        people: list[str] | None = None,
        places: list[str] | None = None,
        label: str | None = None,
        previous_page: str | None = None,
        request_boxes: bool = True,
    ) -> str:
        """The verbatim-transcription system prompt plus the context that helps
        the model READ: the family's known names (a familiar name is read
        correctly, not guessed letter-by-letter), the places, the pile's label,
        and the previous page's text for continuity (user: "whatever
        useful context we have to help it guess better").

        ``request_boxes=False`` swaps the JSON-and-coordinates format for
        plain text — for callers whose geometry comes from elsewhere (the
        ink-column batch measures from the rec's ink)."""
        lines = [cls._READING_RULES + (cls.FORMAT_JSON if request_boxes else cls.FORMAT_PLAIN)]
        if people or places:
            lines.append(
                "Context to help you read — known family people: "
                f"{', '.join(people) if people else 'none'}. "
                f"Known places: {', '.join(places) if places else 'none'}. "
                "Use these spellings when the writing matches them."
            )
        if label:
            lines.append(f"This page belongs to the pile: {label!r}.")
        if previous_page:
            lines.append(f"The previous page of this document read:\n---\n{previous_page}\n---")
        return "\n".join(lines)

    # the image suffixes the vision call accepts, and the MIME type each sends
    _MIME_BY_SUFFIX: ClassVar[dict[str, str]] = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
    }

    model: str = ModelConfig.VISION_MODEL
    system: str = SYSTEM
    user_text: str | None = None
    # the endpoint the caller states; None is the gateway default (resolved
    # by ``endpoint``, AIClient's own rule) — an options value is never an
    # empty URL
    base_url: str | None = None
    api_key: str | None = None
    timeout: float = 900.0
    max_tokens: int = 64000
    urlopen: Callable[..., Any] | None = None

    def __post_init__(self) -> None:
        """An options value always names the model it reads with: a blank
        model is not "the default", it is a call with nothing to call."""
        if not self.model or not self.model.strip():
            raise ValueError("VlmOptions needs a model — an unnamed read has nothing to call")

    @property
    def endpoint(self) -> str:
        """The base URL the call goes to: the stated one, or the gateway's
        default when the options name none — the same rule the client
        applies, so a caller that names no endpoint gets the gateway."""
        return self.base_url or AIClient.DEFAULT_BASE_URL

    @property
    def model_slug(self) -> str:
        """The model's name as a filename part — the experiments run several
        models on one page, and each trial's reading and report are named for
        the model they measured. A name that reduces to nothing cannot name a
        file, so it is refused rather than written unnamed."""
        slug = self.model.replace("/", "-").replace("@", "")
        if not slug:
            raise ValueError(f"the model {self.model!r} names no output file")
        return slug

    def run(self, transcribe: Callable[..., VlmAnswer], image: Path) -> VlmAnswer:
        """This spec's call: the config travels as named arguments, so one
        rung of the retry ladder is one value."""
        return transcribe(
            image,
            model=self.model,
            system=self.system,
            user_text=self.user_text,
            base_url=self.endpoint,
            api_key=self.api_key,
            timeout=self.timeout,
            max_tokens=self.max_tokens,
            urlopen=self.urlopen,
        )


def transcribe_images_vlm(images: list[Path], *, options: VlmOptions | None = None) -> VlmAnswer:
    """ONE multimodal call carrying several images — a page read in strips,
    sent together so the model sees the whole page in one answer. The images
    ride the user message in order, so a prompt can name them by position;
    the payload, the seam and the thinking-disabled flag are the single-image
    call's own."""
    if not images:
        raise VlmError("transcribe_images_vlm needs at least one image")
    opts = options or VlmOptions()
    user_content: list[ImageContent | TextContent] = []
    for image in images:
        mime = VlmOptions._MIME_BY_SUFFIX.get(image.suffix.lower(), "application/octet-stream")
        data_url = f"data:{mime};base64," + base64.b64encode(image.read_bytes()).decode("ascii")
        user_content.append(ImageContent(url=data_url))
    if opts.user_text:
        user_content.append(TextContent(text=opts.user_text))
    return _content_and_usage(
        _vision_post(
            base_url=opts.endpoint,
            key=opts.api_key or find_api_key(),
            payload=ChatRequest(
                model=opts.model,
                messages=[
                    ChatMessage(role="system", content=opts.system),
                    ChatMessage(role="user", content=user_content),
                ],
                temperature=0,
                max_tokens=opts.max_tokens,
                reasoning=Reasoning(enabled=False),
            ),
            timeout=opts.timeout,
            urlopen=opts.urlopen,
        )
    )


# lucidlint: ignore long-param-list one required argument (image) plus defaulted call options
def transcribe_image_vlm(
    image: Path,
    *,
    model: str = ModelConfig.VISION_MODEL,
    system: str = VlmOptions.SYSTEM,
    user_text: str | None = None,
    base_url: str = AIClient.DEFAULT_BASE_URL,
    api_key: str | None = None,
    timeout: float = 900.0,
    max_tokens: int = 64000,
    urlopen: Callable[..., Any] | None = None,
) -> VlmAnswer:
    """One multimodal call; returns the answer and its token usage — the cost
    measure. ``user_text`` rides the user message alongside the image.
    ``max_tokens`` bounds the completion: reasoning models need large
    headroom for location tasks (64000) but a line-crop classification is
    done with a small budget (1000). ``urlopen`` is the test seam (DI, never
    monkeypatch); None uses urllib.request.urlopen."""
    mime = VlmOptions._MIME_BY_SUFFIX.get(image.suffix.lower(), "application/octet-stream")
    data_url = f"data:{mime};base64," + base64.b64encode(image.read_bytes()).decode("ascii")
    user_content: list[ImageContent | TextContent] = [ImageContent(url=data_url)]
    if user_text:
        user_content.append(TextContent(text=user_text))
    return _content_and_usage(
        _vision_post(
            base_url=base_url,
            key=api_key or find_api_key(),
            payload=ChatRequest(
                model=model,
                messages=[
                    ChatMessage(role="system", content=system),
                    ChatMessage(role="user", content=user_content),
                ],
                temperature=0,
                max_tokens=max_tokens,
                # thinking disabled: transcription is an extraction task, not a
                # judgment — a reasoning model will otherwise spend the whole
                # budget reasoning and return empty content. A model that
                # rejects the param gets one retry without it (the AIClient
                # house pattern).
                reasoning=Reasoning(enabled=False),
            ),
            timeout=timeout,
            urlopen=urlopen,
        )
    )


def _content_and_usage(response: ChatResponse) -> VlmAnswer:
    """The answer and its usage from one chat-completions response. The
    model's thinking is always captured — a failed call is diagnosable
    from its trace. Mirrors AIClient.last_reasoning."""
    reasoning = response.usage.reasoning or ""
    if response.finish_reason == "length" and not response.answer.strip():
        raise VlmError(
            "vision model produced only reasoning tokens, no content — "
            f"the max_tokens limit was hit. reasoning={len(reasoning)} chars, "
            f"tokens={response.usage.completion_tokens}. tail: …{reasoning[-300:]}"
        )
    if not response.answer.strip():
        raise VlmError(
            f"vision model returned empty content (finish_reason={response.finish_reason}); "
            f"reasoning={len(reasoning)} chars, tokens={response.usage.completion_tokens}. "
            f"tail: …{reasoning[-300:]}"
        )
    return VlmAnswer(response.answer, response.usage)


def _vision_post(
    *,
    base_url: str,
    key: str,
    payload: ChatRequest,
    timeout: float,
    urlopen: Callable[..., Any] | None,
) -> ChatResponse:
    """POST one chat-completions payload. On a 400/422 that the model
    blames on the ``reasoning`` param, retry once without it; every other
    failure surfaces as VlmError (the module's contract)."""
    do_open = urlopen or urllib.request.urlopen
    while True:
        try:
            with do_open(
                urllib.request.Request(
                    f"{base_url.rstrip('/')}/chat/completions",
                    data=json.dumps(payload.to_dict()).encode("utf-8"),
                    headers=HttpHeaders(
                        content_type="application/json",
                        authorization=f"Bearer {key}",
                        user_agent=HttpHeaders.USER_AGENT,
                        # A gateway in front of the model may cache completions,
                        # and a measurement served from that cache is not a
                        # measurement: a cached reply "answers" in 0.3s where the
                        # real call takes minutes, with byte-identical tokens —
                        # which hid several render fixes behind stale answers
                        # before it was caught. The project caches its own
                        # readings (the .vlm.json sidecars), so this is always on.
                        skip_gateway_cache=True,
                    ).to_dict(),
                    method="POST",
                ),
                timeout=timeout,
            ) as response:
                raw = response.read().decode("utf-8", "replace")
                try:
                    body = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise VlmError(
                        f"vision endpoint answered HTTP {response.status} with no JSON "
                        f"({len(raw)} bytes): {raw[:200]!r}"
                    ) from exc
                try:
                    return ChatResponse.from_dict(body)
                except (KeyError, IndexError, TypeError) as exc:
                    raise VlmError(f"unexpected vision response: {json.dumps(body)[:300]}") from exc
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:300]
            if e.code in (400, 422) and payload.reasoning is not None:
                # model doesn't understand the reasoning param — retry once
                # without it (mirrors AIClient._post)
                payload = replace(payload, reasoning=None)
                logger.info(
                    "model %s rejected the reasoning param (HTTP %d); retrying without it",
                    payload.model,
                    e.code,
                )
                continue
            raise VlmError(f"vision model call failed: HTTP {e.code} - {detail}") from e
        except VlmError:
            raise  # the response's own contract failure — already the module's error
        # lucidlint: ignore broad-except the module's contract — every failure surfaces as VlmError
        except Exception as exc:  # network or API errors surface loudly
            raise VlmError(f"vision model call failed: {exc}") from exc


def line_orientation_degrees(crop: Path, *, max_tokens: int = 4000, timeout: float = 120.0) -> float:
    """The exact clockwise angle of one clipped text line, in degrees.
    A single line crop is a trivial task for the model — ~600 total tokens,
    ~6s — vs the full-page location call that burned 64K reasoning tokens
    with zero content. The exact value disambiguates the
    90-vs-270 flip the rounded question never could."""
    answer = transcribe_image_vlm(
        crop,
        system="You measure text orientation precisely.",
        user_text=VlmOptions.ANGLE_PROMPT,
        max_tokens=max_tokens,
        timeout=timeout,
    )
    match = re.search(r"-?\d+(?:\.\d+)?", answer.answer)
    if not match:
        raise VlmError(f"could not parse an angle from the model's answer: {answer.answer[:80]!r}")
    return float(match.group(0)) % 360


def selfreport_words(
    image: Path,
    guess_text: str,
    *,
    people: list[str] | None = None,
    places: list[str] | None = None,
    transcribe: Any = None,
) -> list[UnsureWord]:
    """The transcription model's own doubt (user): which of its
    words is it least sure of, or that read oddly in context — the flag
    source that replaces the noisy cross-reader agreement. ``transcribe``
    is the injectable seam (transcribe_image_vlm shape). The guess text is
    numbered so the model can cite exact lines; the returned list is
    validated (int lines, string words)."""
    numbered = "\n".join(f"{i + 1}| {line}" for i, line in enumerate(guess_text.split("\n")))
    system = VlmOptions.SELFREPORT_SYSTEM.format(
        people=", ".join(people) if people else "none",
        places=", ".join(places) if places else "none",
    )
    call = transcribe if transcribe is not None else transcribe_image_vlm
    # The second pass either runs or the page carries no flags: one retry,
    # then carry on — no fallback, and no flag is not a claim of certainty.
    data: Any = None
    for attempt in (1, 2):
        try:
            answer = call(image, system=system, user_text=f"Your transcription:\n{numbered}")
            data = extract_json(answer.answer)
            break
        except VlmError as e:
            logger.warning("selfreport attempt %d failed for %s: %s", attempt, image.name, str(e)[:160])
            if attempt == 2:
                return []  # carry on: no flags, and the page is not failed
    unsure = data.get("unsure", []) if isinstance(data, dict) else []
    validated: list[UnsureWord] = []
    for entry in unsure:
        if not isinstance(entry, dict):
            continue
        line = entry.get("line")
        word = entry.get("word")
        if isinstance(line, int) and isinstance(word, str) and word.strip():
            validated.append(UnsureWord(line=line, word=word.strip()))
    return validated


def extract_json(text: str) -> Any:
    """The model's JSON, tolerating a code-fence wrapper (the probe wrapped
    its answer in ```json … ```)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.endswith(VlmOptions._CODE_FENCE):
            stripped = stripped[: -VlmOptions._CODE_FENCE_LEN]
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError:
                raise VlmError(f"the model's answer carried no JSON: {text[:300]}") from None
        raise VlmError(f"the model's answer carried no JSON: {text[:300]}") from None


def orientation_report(image: Path, text: str | None = None) -> OrientationReport:
    """The page's text geometry, structured — used by the layout stage when
    the arbiter's scores suggest more than one direction (PRD VR15).

    When the page's transcription is known (``text`` — the guess's
    corrected reading), the report LOCATES that text — the model assigns
    each known line its box and orientation, so the layout keeps the
    authoritative text and a partial report degrades only the geometry,
    never the text (the report's own transcription varies between calls
    and can drop whole paragraphs).
    The report's lines are keyed to the given text's line numbers; an
    unusable entry (no box, no readable direction) is dropped, and a
    report the model did not answer with JSON in the requested shape is
    empty."""
    numbered = "\n".join(f"{i}. {line}" for i, line in enumerate((text or "").splitlines()))
    prompt = VlmOptions._ORIENTATION_PROMPT + numbered if text else VlmOptions._ORIENTATION_TRANSCRIBE_PROMPT
    answer = transcribe_image_vlm(
        image,
        system=VlmOptions._ORIENTATION_SYSTEM,
        user_text=prompt,
    )
    try:
        data = extract_json(answer.answer)
    except VlmError:
        return OrientationReport()
    if not isinstance(data, dict):
        return OrientationReport()
    return OrientationReport.from_answer(data)
