"""Tests for the AI client: the retry/backoff contract, the thinking-param
fallback, JSON extraction, and key resolution. No network — the urlopen is
injected (books_to_anki test pattern)."""

from __future__ import annotations

import io
import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPMessage
from pathlib import Path
from typing import Any

import pytest

from loft.pipeline.model.ai_client import AIClient, AIClientError, find_api_key, json_object
from loft.pipeline.model.chat_message import ChatMessage
from loft.pipeline.model.chat_request import ChatRequest
from loft.pipeline.model.reasoning import Reasoning


class FakeResponse:
    def __init__(self, payload: object, headers: dict[str, str] | None = None) -> None:
        self._payload: str = payload if isinstance(payload, str) else json.dumps(payload)
        # a real response carries headers (`cf-aig-cache-status` among them)
        # and the status the client names when the body is unreadable
        self.headers: dict[str, str] = headers or {}
        self.status: int = 200

    def read(self) -> bytes:
        return self._payload.encode("utf-8")

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


Urlopen = Callable[..., Any]


def make_fake_urlopen(responses: list[object]) -> tuple[Urlopen, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> object:
        raw = request.data
        if isinstance(raw, bytes):
            text = raw.decode("utf-8")
        elif isinstance(raw, bytearray):
            text = bytes(raw).decode("utf-8")
        else:
            text = str(raw)
        calls.append(
            {
                "url": request.full_url,
                "body": json.loads(text),
                "timeout": timeout,
                "headers": dict(request.headers),
            }
        )
        response = responses.pop(0)
        if isinstance(response, urllib.error.HTTPError):
            raise response
        return response

    return urlopen, calls


def http_error(code: int, body: bytes = b"nope") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://fake", code, f"err {code}", HTTPMessage(), io.BytesIO(body))


def test_chat_sends_system_user_and_returns_content() -> None:
    urlopen, calls = make_fake_urlopen([FakeResponse({"choices": [{"message": {"content": '{"ok": true}'}}]})])
    client = AIClient(api_key="k", urlopen=urlopen)
    assert client.chat("sys", "usr") == '{"ok": true}'
    body = calls[0]["body"]
    assert body["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}]
    assert body["temperature"] == 0.0
    assert body["response_format"] == {"type": "json_object"}


def test_chat_sends_no_reasoning_budget_by_default() -> None:
    """The reasoning budget is OFF by default: the CI gateway ignores the
    cap AND reshapes the response (the JSON answer lands in the reasoning
    channel with empty content — the stop-empty cascade), so a thinking
    call must not carry it unless explicitly configured. The opt-in path
    still sends it (the local litellm gateway honors it).

    The switch itself is always on the wire — and it is the field the
    gateway honours (``reasoning.enabled``), never the old
    ``thinking: {"type": …}`` object, which the gateway silently ignored."""
    urlopen, calls = make_fake_urlopen([FakeResponse({"choices": [{"message": {"content": "ok"}}]}) for _ in range(2)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    client.chat("s", "u", reasoning=True)
    assert calls[0]["body"]["reasoning"] == {"enabled": True}
    assert "max_tokens" not in calls[0]["body"]["reasoning"]
    opted = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0, reasoning_budget=6000)
    opted.chat("s", "u", reasoning=True)
    assert calls[1]["body"]["reasoning"] == {"enabled": True, "max_tokens": 6000}


def test_a_budget_without_the_switch_is_refused_at_construction() -> None:
    """A cap is not a request: a budget on a disabled reasoning state is
    refused, not silently dropped, so a caller that set both sees the
    mistake instead of a call that quietly ran without a cap. With no
    reasoning state at all, no reasoning object goes on the wire."""
    with pytest.raises(ValueError, match="budget"):
        Reasoning(enabled=False, budget=6000)

    request = ChatRequest(
        model="m",
        messages=[ChatMessage(role="user", content="u")],
        temperature=0.0,
        max_tokens=10,
    )
    assert "reasoning" not in request.to_dict()


def test_reasoning_text_rides_the_request_state_it_belongs_to() -> None:
    """``with_text`` returns a new value with the reply's deliberation and
    the same request state; ``has_text`` says whether the reply carried
    any. The wire record is unchanged by recording a reply."""
    asked = Reasoning(enabled=True, budget=6000)
    replied = asked.with_text("I weighed the lead.")
    assert not asked.has_text
    assert replied.has_text
    assert replied.text == "I weighed the lead."
    assert replied.budget == 6000
    assert replied.wire() == asked.wire() == {"enabled": True, "max_tokens": 6000}


def gateway_response(content: str, *, reasoning: str | None, reasoning_tokens: int) -> dict[str, object]:
    """A reply shaped like the Cloudflare AI Gateway's: the reasoning in the
    message's ``reasoning`` field (null when the model did not deliberate)
    and the token count in the usage record."""
    return {
        "id": "gen-fixture-0001",
        "choices": [
            {
                "message": {"role": "assistant", "content": content, "reasoning": reasoning},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 40,
            "total_tokens": 1240,
            "reasoning_tokens": reasoning_tokens,
        },
    }


def test_a_thinking_request_asks_for_reasoning_on_the_wire() -> None:
    """The gateway honours ``reasoning: {"enabled": true}``. The
    Anthropic-style ``thinking: {"type": "enabled"}`` object it used to
    send was silently ignored — every thinking turn came back
    ``reasoning: null``, ``reasoning_tokens: 0``, while the same prompt
    with the ``reasoning`` object returned thousands of reasoning
    characters (the arc-stall probe's measurement). The request must carry
    the field the endpoint reads, and not the dead one."""
    urlopen, calls = make_fake_urlopen(
        [FakeResponse(gateway_response("ok", reasoning="I weighed the lead.", reasoning_tokens=12))]
    )
    AIClient(api_key="k", urlopen=urlopen).chat("s", "u", reasoning=True)
    body = calls[0]["body"]
    assert body["reasoning"] == {"enabled": True}
    assert "thinking" not in body, "the gateway ignores the Anthropic-style thinking object"


def test_a_thinking_reply_carries_its_reasoning_and_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    """The deliberation path that already exists (``last_reasoning``) is
    kept: a reply that DID reason captures it, and no degradation warning
    fires."""
    urlopen, _ = make_fake_urlopen(
        [FakeResponse(gateway_response('{"ok": true}', reasoning="I weighed the lead.", reasoning_tokens=12))]
    )
    client = AIClient(model="deepseek/deepseek-v4-flash", api_key="k", urlopen=urlopen)
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.model.ai_client"):
        assert client.chat("s", "u", reasoning=True) == '{"ok": true}'
    assert client.last_reasoning == "I weighed the lead."
    assert "no reasoning" not in caplog.text


def test_a_thinking_reply_with_no_reasoning_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    """The failure this fixes was SILENT: a thinking request came back with
    ``reasoning: null`` and ``reasoning_tokens: 0`` on every turn and
    nothing said so. A reply that carries no reasoning must now be reported,
    naming the model, the response id, the finish reason and the reasoning
    length (never the reasoning text itself, which is family content)."""
    urlopen, _ = make_fake_urlopen([FakeResponse(gateway_response('{"ok": true}', reasoning=None, reasoning_tokens=0))])
    client = AIClient(model="deepseek/deepseek-v4-flash", api_key="k", urlopen=urlopen)
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.model.ai_client"):
        assert client.chat("s", "u", reasoning=True) == '{"ok": true}'
    assert client.last_reasoning == ""
    assert "deepseek/deepseek-v4-flash" in caplog.text
    # the response id and finish reason let the warning be traced to its turn
    assert "gen-fixture-0001" in caplog.text
    assert "finish_reason='stop'" in caplog.text
    # the reasoning text itself is never logged — it is family content
    assert "reasoning_len=0" in caplog.text
    assert "reasoning_tokens=0" in caplog.text


def test_the_answer_in_reasoning_is_none_when_the_reasoning_holds_none() -> None:
    """The stop-empty branch asks ``AIClient._answer_from_reasoning`` for an
    answer; an empty, a non-reasoning or a prose-only reasoning channel holds
    none, so the answer is None without a hand-written truthiness guard of its
    own."""
    client = AIClient(api_key="k")
    assert client._answer_from_reasoning(Reasoning(enabled=True, text="")) is None
    assert client._answer_from_reasoning(Reasoning(enabled=False, text='{"ok": true}')) is None
    assert client._answer_from_reasoning(Reasoning(enabled=True, text="Let me weigh the evidence once more.")) is None

    urlopen, _ = make_fake_urlopen([FakeResponse(gateway_response('{"ok": true}', reasoning=None, reasoning_tokens=0))])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    assert client.chat("s", "u", reasoning=True) == '{"ok": true}'


def test_the_answer_in_reasoning_is_the_text_when_it_parses_as_json() -> None:
    """The reasoning channel that parses as the JSON answer holds the answer —
    ``AIClient._answer_from_reasoning`` returns it, so the recovery
    substitutes it for the empty completion."""
    verdict = '{"relevant": true, "contradiction": {"found": false, "detail": ""}}'
    assert AIClient(api_key="k")._answer_from_reasoning(Reasoning(enabled=True, text=verdict)) == verdict

    stop_empty: dict[str, object] = {
        "choices": [{"message": {"content": "", "reasoning": verdict}, "finish_reason": "stop"}]
    }
    urlopen, _ = make_fake_urlopen([FakeResponse(stop_empty)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    assert client.chat("s", "u", reasoning=True) == verdict


def test_chat_retries_transient_errors_with_backoff() -> None:
    sleeps: list[float] = []
    urlopen, _ = make_fake_urlopen(
        [
            http_error(503),
            http_error(429),
            FakeResponse({"choices": [{"message": {"content": "ok"}}]}),
        ]
    )
    client = AIClient(api_key="k", urlopen=urlopen, max_retries=2, _sleep=sleeps.append)
    assert client.chat("s", "u") == "ok"
    assert sleeps == [2.0, 4.0]


def test_chat_gives_up_after_max_retries() -> None:
    urlopen, _ = make_fake_urlopen([http_error(503), http_error(503), http_error(503)])
    client = AIClient(api_key="k", urlopen=urlopen, max_retries=2, _sleep=lambda _s: None)
    with pytest.raises(AIClientError):
        client.chat("s", "u")


def test_a_body_that_is_not_json_is_retried_as_a_transport_failure() -> None:
    """The gateway answered 200 with a whitespace body (measured in CI
    2026-11-24: every review eval errored at the same byte offset). A 200 with
    no JSON is the transport failing, not an answer, so it costs a retry."""
    sleeps: list[float] = []
    urlopen, calls = make_fake_urlopen(
        [FakeResponse(" \n  \n "), FakeResponse({"choices": [{"message": {"content": '{"ok": true}'}}]})]
    )
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=sleeps.append, max_retries=2)
    assert client.chat("s", "u") == '{"ok": true}'
    assert len(calls) == 2


def test_a_body_that_is_not_json_fails_with_its_status_when_the_budget_is_spent() -> None:
    urlopen, calls = make_fake_urlopen([FakeResponse("   ") for _ in range(3)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda _: None, max_retries=2)
    with pytest.raises(AIClientError, match="no JSON"):
        client.chat("s", "u")
    assert len(calls) == 3


def test_chat_retries_without_reasoning_params_on_400() -> None:
    urlopen, calls = make_fake_urlopen([http_error(400), FakeResponse({"choices": [{"message": {"content": "ok"}}]})])
    client = AIClient(api_key="k", urlopen=urlopen, max_retries=0, _sleep=lambda _s: None)
    assert client.chat("s", "u", reasoning=True) == "ok"
    retry = calls[1]["body"]
    assert "thinking" not in retry and "reasoning" not in retry  # both params dropped; retry budget untouched
    assert retry["temperature"] == 0.0  # the deterministic non-thinking path


def test_chat_reports_a_hard_client_error_with_its_body() -> None:
    """A 4xx that is not the reasoning-param case is a HARD error: report the
    status and the body, then stop. It used to fall through to the
    empty-completion path, so a 400 "Invalid model name" (the eval pointed at
    the wrong gateway) read as "empty response from API (finish_reason=n/a)"
    and was retried as if transient — the real failure stayed invisible for a
    whole session (2026-10-19).

    A non-thinking call still carries `thinking: false`, so the FIRST 400 is
    the documented param-rejection fallback (one retry without the params);
    the second is the hard error. The point is that the loop then STOPS, with
    the body in the message, instead of burning the empty-completion retries.
    """
    body = b'{"error":{"message":"Invalid model name passed in model=dynamic/fallback2"}}'
    urlopen, calls = make_fake_urlopen([http_error(400, body), http_error(400, body)])
    client = AIClient(api_key="k", urlopen=urlopen, max_retries=2, _sleep=lambda _s: None)
    with pytest.raises(AIClientError, match="model API error 400.*Invalid model name"):
        client.chat("s", "u")
    assert len(calls) == 2, "the param fallback, then the hard error — never the empty-completion retries"


def test_chat_reports_an_expired_key_as_itself() -> None:
    """A 401 is a hard error too: an expired or rotated key must say so — it
    must never masquerade as an empty completion."""
    urlopen, calls = make_fake_urlopen([http_error(401, b'{"error":{"message":"This API key has expired"}}')])
    client = AIClient(api_key="k", urlopen=urlopen, max_retries=2, _sleep=lambda _s: None)
    with pytest.raises(AIClientError, match="model API error 401.*expired"):
        client.chat("s", "u")
    assert len(calls) == 1


def test_chat_rejects_malformed_response() -> None:
    urlopen, _ = make_fake_urlopen([FakeResponse({"unexpected": True})])
    client = AIClient(api_key="k", urlopen=urlopen)
    with pytest.raises(AIClientError):
        client.chat("s", "u")


def test_chat_rejects_null_choice_cleanly() -> None:
    # a provider returning "choices": [null] must raise the clean
    # AIClientError, not an AttributeError — a null choice is an empty
    # completion: retried to the budget, then the clean error
    urlopen, _ = make_fake_urlopen([FakeResponse({"choices": [None]}) for _ in range(3)])
    client = AIClient(api_key="k", urlopen=urlopen)
    with pytest.raises(AIClientError, match="empty response"):
        client.chat("s", "u")


def test_chat_retries_an_empty_completion(caplog: pytest.LogCaptureFixture) -> None:
    """A 200 with no content is a transient provider failure, not an answer
    — the client must retry it with the same backoff as a 5xx, never
    surface it. The retry logs the response's finish_reason so an
    output-budget-burned completion (length, zero content) is observable."""
    sleeps: list[float] = []
    good: dict[str, object] = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    empty: dict[str, object] = {
        "choices": [{"message": {"content": "", "reasoning_content": "b" * 2000}, "finish_reason": "length"}]
    }
    urlopen, calls = make_fake_urlopen(
        [
            FakeResponse(empty),
            FakeResponse(empty),
            FakeResponse(good),
        ]
    )
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=sleeps.append, max_retries=2)
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.model.ai_client"):
        assert client.chat("s", "u") == '{"ok": true}'
    assert len(calls) == 3, "the empty completions were returned instead of retried"
    assert sleeps == [2.0, 4.0]
    assert "finish_reason=length" in caplog.text
    assert "reasoning_len=2000" in caplog.text


def test_chat_gives_up_on_persistent_empty_completions() -> None:
    sleeps: list[float] = []
    urlopen, _ = make_fake_urlopen([FakeResponse({"choices": [{"message": {"content": ""}}]}) for _ in range(3)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=sleeps.append, max_retries=2)
    with pytest.raises(AIClientError, match="empty response from API"):
        client.chat("s", "u")


def test_a_stalled_reasoning_call_retries_on_a_fresh_sample() -> None:
    """A reasoning completion that stalls (finish_reason "length", zero
    content) is retried ONCE with the reasoning KEPT: a fresh temperature
    sample and nothing else — no budget change, no prompt rewrite — free
    of the retry budget (arXiv:2502.08235's sample-and-select; the
    measured CI failure: a tighter budget was ignored by the gateway and
    a conclude-now nudge made the model wrap up inside its thinking and
    emit no content)."""
    stalled: dict[str, object] = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    good: dict[str, object] = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    urlopen, calls = make_fake_urlopen([FakeResponse(stalled), FakeResponse(good)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    assert client.chat("s", "u", reasoning=True) == '{"ok": true}'
    assert len(calls) == 2
    assert calls[0]["body"]["reasoning"] == {"enabled": True}
    retry = calls[1]["body"]
    assert retry["reasoning"] == {"enabled": True}  # reasoning stays on
    assert "max_tokens" not in retry["reasoning"]  # no budget by default — the CI gateway reshapes the response with it
    assert retry["temperature"] == 0.5  # a genuinely different sample
    assert retry["messages"] == calls[0]["body"]["messages"]  # the prompt is never rewritten


def test_stop_empty_recovers_the_reasoning_answer() -> None:
    """A stop-empty completion whose reasoning holds the structured answer
    IS the answer — the client recovers it instead of retrying (measured:
    deepseek-v4-flash via the CI gateway returns the verdict JSON in the
    reasoning channel with content=="" on some draws)."""
    verdict = '{"relevant": true, "contradiction": {"found": false, "detail": ""}}'
    stop_empty: dict[str, object] = {
        "choices": [{"message": {"content": "", "reasoning": verdict}, "finish_reason": "stop"}]
    }
    urlopen, _ = make_fake_urlopen([FakeResponse(stop_empty)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    assert client.chat("s", "u", reasoning=True) == verdict


def test_stop_empty_without_reasoning_still_retries() -> None:
    """A stop-empty with NO reasoning is a genuine failure — the retry
    path still applies (the reasoning-recovery is only for answers that
    landed in the thinking channel)."""
    urlopen, _ = make_fake_urlopen([FakeResponse({"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]})])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    with pytest.raises(AIClientError, match="empty response from API"):
        client.chat("s", "u", reasoning=True)


def test_stop_empty_with_prose_reasoning_still_retries() -> None:
    """A stop-empty whose reasoning is deliberation prose (no parseable
    JSON) is a genuine failure — the recovery is gated on the reasoning
    holding the structured answer, so the retry path still applies
    (review-bot finding on PR #62)."""
    prose: dict[str, object] = {
        "choices": [
            {
                "message": {"content": "", "reasoning": "Let me weigh the evidence once more. The records are clear."},
                "finish_reason": "stop",
            }
        ]
    }
    urlopen, _ = make_fake_urlopen([FakeResponse(prose)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    with pytest.raises(AIClientError, match="empty response from API"):
        client.chat("s", "u", reasoning=True)


def test_stop_empty_recovery_is_thinking_only() -> None:
    """The recovery is gated on thinking-enabled calls — a non-thinking
    request's reasoning channel (a rare provider quirk) is not treated as
    the answer."""
    verdict = '{"ok": true}'
    stop_empty: dict[str, object] = {
        "choices": [{"message": {"content": "", "reasoning": verdict}, "finish_reason": "stop"}]
    }
    urlopen, _ = make_fake_urlopen([FakeResponse(stop_empty)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    with pytest.raises(AIClientError, match="empty response from API"):
        client.chat("s", "u")


def test_stream_failed_empty_recovery_with_an_answer_is_recovered() -> None:
    """A finish_reason=error completion (a stream failure) whose reasoning
    holds the verdict JSON is recovered like the stop-empty — measured on
    the CI gateway: 9,852 reasoning chars carrying the answer, empty
    content, and a retry into the same provider hiccup (run 37121357929)."""
    verdict = '{"relevant": true, "contradiction": {"found": false, "detail": ""}}'
    errored: dict[str, object] = {
        "choices": [{"message": {"content": "", "reasoning": "Let me weigh it…" + verdict}, "finish_reason": "error"}]
    }
    urlopen, _ = make_fake_urlopen([FakeResponse(errored)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    assert client.chat("s", "u", reasoning=True) == "Let me weigh it…" + verdict


def test_json_object_takes_the_last_of_multiple_objects() -> None:
    """A reasoning preamble followed by the verdict is the shape the model
    emits — a slice spanning both failed with "Extra data": the LAST
    complete object wins."""
    assert json_object('{"type":"reasoning","text":"..."}\n{"verdict": "x"}') == {"verdict": "x"}
    assert json_object('{"a": 1}\n{"b": 2}') == {"b": 2}


def test_json_object_skips_a_malformed_brace() -> None:
    assert json_object('{"a": 1} {"broken": }\n{"b": 2}') == {"b": 2}


def test_json_object_tolerates_fences() -> None:
    assert json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert json_object('Here you go: {"a": 1} — done') == {"a": 1}


def test_json_object_rejects_missing_json() -> None:
    with pytest.raises(AIClientError):
        json_object("no json here")


def test_find_api_key_prefers_environment() -> None:
    assert find_api_key(_env={"OPENCODE_API_KEY": "env-key"}) == "env-key"


def test_find_api_key_ignores_the_loft_legacy_env(tmp_path: Path) -> None:
    """LOFT_AI_KEY is the retired secret name — a stale value must never
    defeat the gateway tokens."""
    with pytest.raises(AIClientError):
        find_api_key(_env={"LOFT_AI_KEY": "stale-token"}, _home=tmp_path)


def test_the_fresh_sample_rescue_fires_once_then_terminates() -> None:
    """The fresh-sample rescue is bounded to ONE attempt — a second
    length-limited stall is a persistent one and must take the terminating
    backoff path, never loop unboundedly (review-bot finding on PR #62:
    the unbound branch would re-issue forever with no counter)."""
    stalled: dict[str, object] = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    good: dict[str, object] = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    urlopen, calls = make_fake_urlopen([FakeResponse(stalled), FakeResponse(stalled), FakeResponse(good)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=2)
    assert client.chat("s", "u", reasoning=True) == '{"ok": true}'
    assert [c["body"]["temperature"] for c in calls] == [0.3, 0.5, 0.5]  # ONE fresh-sample retry, then backoff


def test_the_fresh_sample_rescue_gives_up_on_a_persistent_stall() -> None:
    """Two stalls with no recovery exhaust the retry budget — the give-up
    contract holds even when the stall persists (never an infinite
    loop)."""
    stalled: dict[str, object] = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    urlopen, _ = make_fake_urlopen([FakeResponse(stalled) for _ in range(3)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda s: None, max_retries=0)
    with pytest.raises(AIClientError, match="empty response from API"):
        client.chat("s", "u", reasoning=True)


def test_find_api_key_prefers_openai_api_key(tmp_path: Path) -> None:
    """The gateway token's env name wins over every legacy source."""
    assert (
        find_api_key(
            _env={"OPENAI_API_KEY": "gw", "CLOUDFLARE_AIGATEWAY_TOKEN": "cf", "OPENCODE_API_KEY": "legacy"},
            _home=tmp_path,
        )
        == "gw"
    )


def test_find_api_key_reads_opencode_auth(tmp_path: Path) -> None:
    auth_dir = tmp_path / ".local" / "share" / "opencode"
    auth_dir.mkdir(parents=True)
    _ = (auth_dir / "auth.json").write_text(
        json.dumps({"opencode-go": {"type": "api", "key": "auth-key"}}), encoding="utf-8"
    )
    assert find_api_key(_env={}, _home=tmp_path) == "auth-key"


def test_find_api_key_raises_when_missing(tmp_path: Path) -> None:
    with pytest.raises(AIClientError):
        find_api_key(_env={}, _home=tmp_path)


def test_find_api_key_raises_on_corrupt_auth_file(tmp_path: Path) -> None:
    """A config file that exists but is corrupt is an operator error — it
    surfaces loudly, never silently treated as 'no key' (fail-fast)."""
    auth_dir = tmp_path / ".local" / "share" / "opencode"
    auth_dir.mkdir(parents=True)
    (auth_dir / "auth.json").write_text("this is not json", encoding="utf-8")
    with pytest.raises(AIClientError, match="auth file"):
        find_api_key(_env={}, _home=tmp_path)


def test_chat_null_message_is_a_clean_error() -> None:
    # a provider returning {"choices": [{"message": null}]} must raise the
    # clean AIClientError, not an AttributeError that escapes as a 500
    urlopen, _ = make_fake_urlopen([FakeResponse({"choices": [{"message": None}]}) for _ in range(3)])
    client = AIClient(api_key="k", urlopen=urlopen)
    with pytest.raises(AIClientError):
        client.chat("s", "u")


def test_a_retry_is_a_new_sample_never_a_cached_replay() -> None:
    """The gateway caches a completion by request body, so re-sending the same
    body after an empty answer replays that answer (measured on the real
    gateway: three attempts, one response id, `cf-aig-cache-status: HIT`,
    identical reasoning bytes). A retry must therefore skip the cache — the
    first attempt may be served from it, later ones must not."""
    empty: dict[str, object] = {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}
    good: dict[str, object] = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    urlopen, calls = make_fake_urlopen([FakeResponse(empty), FakeResponse(good)])
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda _s: None, max_retries=2)
    assert client.chat("s", "u") == '{"ok": true}'

    assert "Cf-aig-skip-cache" not in calls[0]["headers"], "the first attempt should be cacheable"
    assert calls[1]["headers"]["Cf-aig-skip-cache"] == "true", "the retry replayed from the cache"


def test_a_cached_empty_completion_is_named_in_the_retry_log(caplog: pytest.LogCaptureFixture) -> None:
    """When the retry does come back from the cache, the log says so — the
    difference between "the provider is failing" and "we are replaying"."""
    empty = {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}
    good = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    urlopen, _ = make_fake_urlopen(
        [FakeResponse(empty, {"cf-aig-cache-status": "HIT"}), FakeResponse(good, {"cf-aig-cache-status": "MISS"})]
    )
    client = AIClient(api_key="k", urlopen=urlopen, _sleep=lambda _s: None)
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.model.ai_client"):
        client.chat("s", "u")
    assert "gateway_cache=HIT" in caplog.text


def test_a_measurement_client_never_reads_the_gateway_cache() -> None:
    """`fresh=True` is the eval's client: every attempt skips the cache, so a
    second run samples the model instead of replaying the first run's answer
    (measured: an identical repeat came back with the previous run's response
    id and `cf-aig-cache-status: HIT`, so "run it twice" was one run twice)."""
    good: dict[str, object] = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    urlopen, calls = make_fake_urlopen([FakeResponse(good)])
    AIClient(api_key="k", urlopen=urlopen, fresh=True).chat("s", "u")
    assert calls[0]["headers"]["Cf-aig-skip-cache"] == "true", "a measurement was served from the cache"
