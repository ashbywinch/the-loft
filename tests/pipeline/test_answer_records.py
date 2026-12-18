"""The route answers' wires, and the boundary response that writes them."""

from __future__ import annotations

from loft.app.api.answer_response import AnswerResponse
from loft.app.api.assess_answer import AssessAnswer
from loft.app.api.device_poll_answer import DevicePollAnswer
from loft.app.api.device_poll_reply import DevicePollReply
from loft.app.api.ok_answer import OkAnswer
from loft.archive.assessment import Assessment


def test_ok_answer_is_the_bare_acknowledgement() -> None:
    assert OkAnswer().to_dict() == {"ok": True}


def test_assess_answer_is_the_assessment_under_ok() -> None:
    answer = AssessAnswer(Assessment("A week in the flat", (), (), ()))
    assert answer.to_dict() == {
        "ok": True,
        "title": "A week in the flat",
        "extractions": [],
        "facts": [],
        "questions": [],
    }


def test_device_poll_reply_completes_or_carries_the_grants_own_answer() -> None:
    assert DevicePollReply.completed().to_dict() == {"ok": True, "complete": True}
    assert DevicePollReply.of(DevicePollAnswer.pending()).to_dict() == {"ok": False, "status": "pending"}
    assert DevicePollReply.of(DevicePollAnswer.failed("expired")).to_dict() == {
        "ok": False,
        "status": "error",
        "detail": "expired",
    }


def test_answer_response_writes_the_records_own_wire() -> None:
    assert AnswerResponse(OkAnswer()).body == b'{"ok":true}'
