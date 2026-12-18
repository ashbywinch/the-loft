"""D5 — the service's internal command-apply and sync-cursor routes."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from loft.live.file_store import MemoryStore
from loft.live.page_row import PageState
from loft.live.store import LiveStore
from loft.records.rows_reading import RowsReading
from tests.pipeline.test_server import ServerFixture, make_app_data

PAGE_ID = "b1/p1.jpg"
TOKEN = "service-secret"
PARITY = json.loads((Path(__file__).parent.parent / "fixtures" / "row-adjust-parity.json").read_text(encoding="utf-8"))


def _call(
    port: int, method: str, path: str, *, token: str | None = TOKEN, payload: Any = None
) -> tuple[int, dict[str, Any]]:
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def _seed_page(live: LiveStore) -> None:
    reading = RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": PARITY["page_size"]["width"],
            "height": PARITY["page_size"]["height"],
            "rotation": 0,
            "revision": 1,
            "lines": [{"index": 0, "text": "one", "box": [10, 10, 100, 50], "words": []}],
            "words": PARITY["words"],
        }
    )
    with live.change(actor="import") as change:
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


@pytest.fixture
def service_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("THE_LOFT_SERVICE_TOKEN", TOKEN)
    live = LiveStore.in_memory(app_version="test")
    _seed_page(live)
    fixture = ServerFixture(make_app_data(tmp_path), MemoryStore(), live=live)
    try:
        yield fixture
    finally:
        fixture.close()
        live.close()


def test_internal_command_apply_requires_the_service_token(service_server: ServerFixture) -> None:
    status, _ = _call(
        service_server.port,
        "POST",
        "/internal/commands/apply",
        token=None,
        payload={
            "command_id": "cmd-1",
            "actor": "p-aria",
            "kind": "page.ticks",
            "target_id": PAGE_ID,
            "payload": {"ticks": [{"ordinal": 1, "checked": True}]},
            "base_version": 1,
        },
    )
    assert status == 401
    status, _ = _call(service_server.port, "GET", "/internal/sync/cursor", token="wrong")
    assert status == 401


def test_internal_command_apply_and_cursor_round_trip(service_server: ServerFixture) -> None:
    live = service_server.live
    assert live is not None
    body = {
        "command_id": "cmd-1",
        "actor": "p-aria",
        "kind": "page.ticks",
        "target_id": PAGE_ID,
        "payload": {"ticks": [{"ordinal": 1, "checked": True}]},
        "base_version": 1,
    }
    status, applied = _call(service_server.port, "POST", "/internal/commands/apply", payload=body)
    assert status == 200 and applied == {"command_id": "cmd-1", "outcome": "applied", "reason": ""}
    # a replay is a no-op
    status, replayed = _call(service_server.port, "POST", "/internal/commands/apply", payload=body)
    assert status == 200 and replayed["outcome"] == "applied"
    assert live.pages.require(PAGE_ID).revision == 2

    stale = {
        **body,
        "command_id": "cmd-2",
        "payload": {"ticks": [{"ordinal": 1, "checked": False}]},
    }
    status, parked = _call(service_server.port, "POST", "/internal/commands/apply", payload=stale)
    assert status == 200 and parked["outcome"] == "parked" and "stale" in parked["reason"]

    status, cursor = _call(service_server.port, "GET", "/internal/sync/cursor")
    assert status == 200 and cursor == {"applied_through": 0}
    status, advanced = _call(service_server.port, "POST", "/internal/sync/cursor", payload={"applied_through": 4})
    assert status == 200 and advanced == {"applied_through": 4}
    status, _ = _call(service_server.port, "POST", "/internal/sync/cursor", payload={"applied_through": -1})
    assert status == 400

    bad = {"command_id": "cmd-bad", "actor": "p-aria", "kind": "page.ticks", "target_id": PAGE_ID, "payload": []}
    status, _ = _call(service_server.port, "POST", "/internal/commands/apply", payload=bad)
    assert status == 400


def test_internal_reread_apply_revalidates_and_replays(service_server: ServerFixture) -> None:
    live = service_server.live
    assert live is not None
    body = {
        "command_id": "cmd-reread",
        "actor": "p-aria",
        "kind": "page.reread",
        "target_id": PAGE_ID,
        "payload": {
            "lines": PARITY["lines"],
            "texts": {"1": "one two", "2": "three four", "3": "five six", "4": "seven"},
        },
        "base_version": 1,
    }
    status, applied = _call(service_server.port, "POST", "/internal/commands/apply", payload=body)
    assert status == 200 and applied == {"command_id": "cmd-reread", "outcome": "applied", "reason": ""}
    assert live.pages.require(PAGE_ID).revision == 2
    reading = live.pages.reading_blob(PAGE_ID)
    reading_state = live.pages.reading(PAGE_ID)
    assert reading is not None and reading_state is not None
    assert reading.corrected == reading_state.corrected_sha
    assert [line["text"] for line in reading.lines] == ["one two", "three four", "five six", "seven"]
    assert all(row.source == "human" for row in live.pages.rows(PAGE_ID))

    status, replayed = _call(service_server.port, "POST", "/internal/commands/apply", payload=body)
    assert status == 200 and replayed["outcome"] == "applied"
    assert live.pages.require(PAGE_ID).revision == 2

    stale = {**body, "command_id": "cmd-stale", "base_version": 1}
    status, parked = _call(service_server.port, "POST", "/internal/commands/apply", payload=stale)
    assert status == 200 and parked["outcome"] == "parked" and "stale" in parked["reason"]


def test_internal_message_mirror_and_cursor_round_trip(service_server: ServerFixture) -> None:
    live = service_server.live
    assert live is not None
    message = {
        "session_id": "sess-mirror",
        "ordinal": 1,
        "role": "user",
        "text": "I think so.",
        "thinking": None,
        "created_at": "2026-12-16T12:00:00.000Z",
    }
    status, _ = _call(
        service_server.port,
        "POST",
        "/internal/messages/apply",
        token=None,
        payload=message,
    )
    assert status == 401
    status, applied = _call(service_server.port, "POST", "/internal/messages/apply", payload=message)
    assert status == 200 and applied == {"ok": True, "session_id": "sess-mirror", "ordinal": 1}
    status, replay = _call(service_server.port, "POST", "/internal/messages/apply", payload=message)
    assert status == 200 and replay == applied
    conflict = {**message, "text": "A different line."}
    status, _ = _call(service_server.port, "POST", "/internal/messages/apply", payload=conflict)
    assert status == 409
    status, _ = _call(
        service_server.port,
        "POST",
        "/internal/messages/apply",
        payload={
            "session_id": "sess-mirror",
            "ordinal": 2,
            "role": "assistant",
            "text": "Thank you — that's noted.",
            "thinking": "raw trace",
            "created_at": "2026-12-16T12:00:01.000Z",
        },
    )
    assert status == 200
    session = live.reviews.session("sess-mirror")
    assert session is not None
    assert [(m.role, m.text, m.when) for m in session.attempts[0].messages] == [
        ("user", "I think so.", "2026-12-16T12:00:00.000Z"),
        ("assistant", "Thank you — that's noted.", "2026-12-16T12:00:01.000Z"),
    ]
    assert live.reviews.thinking("sess-mirror", 2) == b"raw trace"
    assert len(live.reviews.messages("sess-mirror")) == 2
    status, _ = _call(
        service_server.port,
        "POST",
        "/internal/messages/apply",
        payload={
            "session_id": "sess-import",
            "ordinal": 1,
            "role": "user",
            "text": "From the import.",
            "thinking": None,
            "created_at": "2026-12-16T12:00:02.000Z",
            "session_kind": "import-review",
        },
    )
    assert status == 200
    imported = live.reviews.session("sess-import")
    assert imported is not None and imported.kind == "import-review"
    status, _ = _call(service_server.port, "POST", "/internal/messages/apply", payload={**message, "ordinal": 4})
    assert status == 409
    status, _ = _call(service_server.port, "POST", "/internal/messages/apply", payload={**message, "role": "system"})
    assert status == 400
    status, cursor = _call(service_server.port, "GET", "/internal/messages/cursor")
    assert status == 200 and cursor == {"messages_through": 0}
    status, advanced = _call(service_server.port, "POST", "/internal/messages/cursor", payload={"messages_through": 7})
    assert status == 200 and advanced == {"messages_through": 7}
    status, monotonic = _call(service_server.port, "POST", "/internal/messages/cursor", payload={"messages_through": 3})
    assert status == 200 and monotonic == {"messages_through": 7}
    status, _ = _call(service_server.port, "POST", "/internal/messages/cursor", payload={"messages_through": -1})
    assert status == 400
