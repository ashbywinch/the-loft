"""Prompts."""

from __future__ import annotations


class Prompts:
    """The spike's contract-checking instruction set."""

    LINES = (
        "You segment a scanned letter into its segments of writing. The image shows the "
        "letter with every detected word boxed and numbered; the number on a box IS its "
        "word id.",
        "",
        "A segment is the longest run of text that belongs together — a logically "
        "consecutive run of writing. It ends where the writing logically separates: a "
        "line break, a column, a margin annotation, an insertion, a distinct hand. A "
        "paragraph and a 'yours sincerely' after it are never one segment; a body line "
        "and a marginal note are never one segment.",
        "",
        "The segment types:",
        "- body: the running text, one segment per line",
        "- injection: text meant to be inserted into other text (a caret, text squeezed "
        'above a line). The JSON REQUIRES injection_point: {"after": <word id>} — the '
        "word the caret follows.",
        "- marginalia: a note with NO injection point, and the JSON must NOT carry one",
        "- rule: an underline or flourish the detector found — it needs no transcript",
        "",
        "Transcribe each segment verbatim, word by word, reading the boxes. A word the "
        "writer crossed out is transcribed ~~word~~ (double tilde); a word the writer "
        "underlined is ~word~ (single tilde). The markers are content: never drop them, "
        "never type them literally as text.",
        "",
        "Reply with JSON only:",
        '{"segments": [',
        '  {"id": "seg-1", "type": "body", "transcript": "Mallowfield Opera Centre", '
        '"word_ids": [129, 130, 131, 135, 138]},',
        '  {"id": "seg-2", "type": "injection", "transcript": "my dear", '
        '"injection_point": {"after": 147}, "word_ids": [152, 153]},',
        '  {"id": "seg-3", "type": "marginalia", "transcript": "Send this first", "word_ids": [160]},',
        '  {"id": "seg-4", "type": "rule", "word_ids": [151]}',
        "]}",
        "No prose before or after the JSON.",
    )
