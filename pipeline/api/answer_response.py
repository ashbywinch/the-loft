"""The HTTP response for one route answer.

The answer class owns its wire; this response writes it at the boundary. The
route's return annotation names the same record (beside its refusal), so the
call site states the shape instead of a bare ``dict`` — and a record whose
wire omits a field keeps that omission, which the dataclass's own fields could
not carry.
"""

from __future__ import annotations

from fastapi.responses import JSONResponse

from pipeline.api.answer_wire import AnswerWire


class AnswerResponse(JSONResponse):
    """One answer record's wire, serialised at the HTTP boundary."""

    def __init__(self, answer: AnswerWire) -> None:
        super().__init__(answer.to_dict())
