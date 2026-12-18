"""D5 — the sync agent: pull, apply idempotently, report, advance, replay.

The clients speak the Worker's and service's internal wire contracts; the
agent drains the permanent outbox and survives a lost response after apply."""

from __future__ import annotations

import json
from typing import Any, override

import pytest

from loft.app.api.local_service import LocalService, LocalServiceError
from loft.app.api.outbox_command import OutboxCommand
from loft.app.api.remote_message import RemoteMessage
from loft.app.api.remote_outbox import RemoteOutbox
from loft.app.api.remote_response import RemoteResponse
from loft.app.api.transcript_mirror import TranscriptMirror
from loft.live.outbox import CommandOutcome, CommandRequest
from loft.live.page_row import PageState
from loft.live.store import LiveStore
from loft.pipeline.sync_agent import SyncAgent
from loft.records.rows_reading import RowsReading

PAGE_ID = "b1/p1.jpg"


def _row(seq: int, command_id: str, kind: str = "page.ticks") -> dict[str, Any]:
    return {
        "seq": seq,
        "command_id": command_id,
        "actor_account_id": "acct-aria",
        "actor_person_id": "p-aria",
        "kind": kind,
        "target_kind": "page" if kind.startswith("page.") else "item",
        "target_id": PAGE_ID if kind.startswith("page.") else "letter-1",
        "payload": {"ticks": [{"ordinal": 1, "checked": True}]} if kind == "page.ticks" else {"text": "hello"},
        "base_version": 1 if kind.startswith("page.") else None,
        "outcome": "pending",
        "reason": None,
        "received_at": "2026-12-15T12:00:00.000Z",
        "applied_at": None,
    }


def test_remote_outbox_and_local_service_speak_the_internal_wire() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
    responses = {
        ("GET", "/internal/outbox?since=7"): (200, {"commands": [_row(8, "cmd-1")], "next": 8}),
        ("POST", "/internal/outbox/cmd-1/result"): (
            200,
            {"operation": "cmd-1", "status": "applied", "reason": None},
        ),
        ("POST", "/internal/commands/apply"): (
            200,
            {"command_id": "cmd-1", "outcome": "applied", "reason": ""},
        ),
        ("GET", "/internal/sync/cursor"): (200, {"applied_through": 7}),
        ("POST", "/internal/sync/cursor"): (200, {"applied_through": 8}),
    }

    def transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> RemoteResponse:
        calls.append((method, url, headers, body))
        base = url.split("https://loft.example", 1)[-1].split("http://127.0.0.1:8000", 1)[-1]
        status, payload = responses[(method, base)]
        return RemoteResponse(status, json.dumps(payload).encode("utf-8"))

    outbox = RemoteOutbox("https://loft.example", "worker-token", transport=transport)
    commands = outbox.commands(7)
    assert len(commands) == 1 and commands[0].command_id == "cmd-1" and commands[0].seq == 8
    assert commands[0].actor_person_id == "p-aria"
    assert commands[0].payload == {"ticks": [{"ordinal": 1, "checked": True}]}
    result = outbox.result("cmd-1", "applied", "")
    assert result["status"] == "applied"

    service = LocalService("http://127.0.0.1:8000", "service-token", transport=transport)
    outcome = service.apply(commands[0])
    assert outcome == CommandOutcome(command_id="cmd-1", outcome="applied", reason="")
    assert service.cursor() == 7
    assert service.advance(8) == 8
    assert calls[0][2]["Authorization"] == "Bearer worker-token"
    assert calls[2][2]["Authorization"] == "Bearer service-token"
    request_body = calls[2][3]
    assert request_body is not None
    body = json.loads(request_body.decode("utf-8"))
    assert body == {
        "actor": "p-aria",
        "base_version": 1,
        "command_id": "cmd-1",
        "kind": "page.ticks",
        "payload": {"ticks": [{"ordinal": 1, "checked": True}]},
        "target_id": PAGE_ID,
    }


class _FakeOutbox(RemoteOutbox):
    def __init__(self, rows: list[OutboxCommand]) -> None:
        super().__init__("https://loft.example", "token")
        self.rows: list[OutboxCommand] = rows
        self.results: list[tuple[str, str, str]] = []

    @override
    def commands(self, since: int = 0) -> tuple[OutboxCommand, ...]:
        return tuple(row for row in self.rows if row.seq > since)

    @override
    def result(self, command_id: str, outcome: str, reason: str = "") -> dict[str, Any]:
        self.results.append((command_id, outcome, reason))
        return {"operation": command_id, "status": outcome, "reason": reason}


class _FakeService(LocalService):
    def __init__(self, store: LiveStore) -> None:
        super().__init__("http://127.0.0.1:8000", "token")
        self.store: LiveStore = store
        self.lose_next_response: bool = False
        self.calls: int = 0

    @override
    def apply(self, command: OutboxCommand) -> CommandOutcome:
        self.calls += 1
        outcome = self.store.apply_command(
            CommandRequest(
                command_id=command.command_id,
                actor=command.actor_person_id or "",
                kind=command.kind,
                target_id=command.target_id,
                payload=command.payload,
                base_version=command.base_version,
            )
        )
        if self.lose_next_response:
            self.lose_next_response = False
            raise LocalServiceError("the response was lost after the apply committed")
        return outcome

    @override
    def cursor(self) -> int:
        return self.store.applied_through()

    @override
    def advance(self, seq: int) -> int:
        return self.store.advance_applied_through(seq)


def _store_with_page() -> LiveStore:
    store = LiveStore.in_memory(app_version="test")
    reading = RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": 600,
            "height": 1600,
            "rotation": 0,
            "revision": 1,
            "lines": [{"index": 0, "text": "one", "box": [10, 10, 100, 50], "words": []}],
        }
    )
    with store.change(actor="import") as change:
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="sha",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=reading,
        )
    return store


def test_a_lost_response_replays_without_duplicating_state() -> None:
    store = _store_with_page()
    try:
        outbox = _FakeOutbox([OutboxCommand.from_dict(_row(5, "cmd-1"))])
        service = _FakeService(store)
        service.lose_next_response = True
        agent = SyncAgent(outbox, service)
        with pytest.raises(LocalServiceError):
            agent.drain()
        assert store.applied_through() == 0
        assert store.pages.require(PAGE_ID).revision == 2

        report = agent.drain()

        assert (report.applied, report.parked, report.rejected) == (1, 0, 0)
        assert store.applied_through() == 5
        assert store.pages.require(PAGE_ID).revision == 2
        assert [(c.ordinal, c.reviewer_person_id, c.state) for c in store.pages.checks(PAGE_ID)] == [
            (1, "p-aria", "checked")
        ]
        assert outbox.results == [("cmd-1", "applied", "")]
        assert len([e for e in store.events_for("cmd-1", entity_kind="command") if e["event_type"] == "applied"]) == 1
    finally:
        store.close()


def test_drain_reports_parked_commands_and_publishes_after_applied() -> None:
    store = _store_with_page()
    try:
        rows = [
            OutboxCommand.from_dict(_row(5, "cmd-1")),
            OutboxCommand.from_dict({**_row(6, "cmd-2"), "base_version": 1}),
        ]
        outbox = _FakeOutbox(rows)
        service = _FakeService(store)
        published: list[bool] = []
        agent = SyncAgent(outbox, service, publish=lambda: published.append(True))

        first = agent.drain()
        assert (first.applied, first.total) == (1, 2)
        assert first.parked == 1
        assert outbox.results[1][1] == "parked" and "stale" in outbox.results[1][2]
        assert store.applied_through() == 6
        assert published == [True]

        second = agent.drain()
        assert second.total == 0
        assert len(outbox.results) == 2
        assert published == [True]
    finally:
        store.close()


def test_the_message_mirror_speaks_the_internal_wire_and_advances_after_apply() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
    message = {
        "seq": 4,
        "session_id": "sess-1",
        "ordinal": 1,
        "request_key": "key-1",
        "role": "user",
        "actor_account_id": "acct-aria",
        "text": "I think so.",
        "thinking": None,
        "created_at": "2026-12-16T12:00:00.000Z",
    }
    responses = {
        ("GET", "/internal/messages?since=3"): (200, {"messages": [message], "next": 4}),
        ("POST", "/internal/messages/apply"): (200, {"ok": True, "session_id": "sess-1", "ordinal": 1}),
        ("GET", "/internal/messages/cursor"): (200, {"messages_through": 3}),
        ("POST", "/internal/messages/cursor"): (200, {"messages_through": 4}),
    }

    def transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> RemoteResponse:
        calls.append((method, url, headers, body))
        base = url.split("https://loft.example", 1)[-1].split("http://127.0.0.1:8000", 1)[-1]
        status, payload = responses[(method, base)]
        return RemoteResponse(status, json.dumps(payload).encode("utf-8"))

    outbox = RemoteOutbox("https://loft.example", "worker-token", transport=transport)
    service = LocalService("http://127.0.0.1:8000", "service-token", transport=transport)
    messages = outbox.messages(3)
    assert messages == (RemoteMessage.from_dict(message),)
    assert messages[0].to_dict() == message
    assert service.messages_cursor() == 3
    assert service.mirror_message(messages[0])["ok"] is True
    assert service.advance_messages_cursor(4) == 4
    assert calls[0][2]["Authorization"] == "Bearer worker-token"
    apply_request = calls[2][3]
    assert apply_request is not None
    apply_body = json.loads(apply_request.decode("utf-8"))
    assert apply_body == message


class _MirrorOutbox(RemoteOutbox):
    def __init__(self, rows: list[RemoteMessage]) -> None:
        super().__init__("https://loft.example", "token")
        self.rows: list[RemoteMessage] = rows
        self.pulled: list[int] = []

    @override
    def messages(self, since: int = 0) -> tuple[RemoteMessage, ...]:
        self.pulled.append(since)
        return tuple(row for row in self.rows if row.seq > since)


class _MirrorService(LocalService):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8000", "token")
        self.cursor_value: int = 0
        self.mirrored: list[int] = []
        self.advanced: list[int] = []

    @override
    def messages_cursor(self) -> int:
        return self.cursor_value

    @override
    def mirror_message(self, message: RemoteMessage) -> dict[str, Any]:
        self.mirrored.append(message.seq)
        return {"ok": True}

    @override
    def advance_messages_cursor(self, seq: int) -> int:
        self.advanced.append(seq)
        self.cursor_value = max(self.cursor_value, seq)
        return self.cursor_value


def test_the_transcript_mirror_pulls_applies_and_advances_each_message() -> None:
    rows = [
        RemoteMessage(4, "sess-1", 1, "k1", "user", "acct-aria", "Hello", None, "2026-12-16T12:00:00.000Z"),
        RemoteMessage(5, "sess-1", 2, None, "assistant", None, "Thanks", "[]", "2026-12-16T12:00:01.000Z"),
    ]
    outbox = _MirrorOutbox(rows)
    service = _MirrorService()
    mirror = TranscriptMirror(outbox, service)
    assert mirror.sync() == 2
    assert outbox.pulled == [0]
    assert service.mirrored == [4, 5]
    assert service.advanced == [4, 5]
    assert service.cursor_value == 5
    assert mirror.sync() == 0
    assert outbox.pulled == [0, 5]


def test_sync_agent_cli_command_is_wired() -> None:
    from loft.cli.cli import build_parser

    args = build_parser().parse_args(["sync", "--service-url", "http://127.0.0.1:9000"])
    assert args.fn.__name__ == "cmd_sync"
    assert args.service_url == "http://127.0.0.1:9000"
    assert build_parser().parse_args(["sync"]).fn.__name__ == "cmd_sync"
