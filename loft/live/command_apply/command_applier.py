"""The command applier: one transaction per command, idempotent and replayable."""

from __future__ import annotations

import json
from typing import Any

from loft.live.command_apply.command_outcome import CommandOutcome
from loft.live.command_apply.command_request import CommandRequest
from loft.live.command_apply.document_commands import DocumentCommands
from loft.live.command_apply.item_commands import ItemCommands
from loft.live.command_apply.page_commands import PageCommands
from loft.live.command_row import CommandProjection
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.tables import EventsTable


class CommandApplier:
    """Apply a remote command through the live store's write seam."""

    def __init__(self, store: Any) -> None:
        self.store: Any = store
        self.events: EventsTable = EventsTable(store.connection)

    def apply(self, request: CommandRequest) -> CommandOutcome:
        """Apply one command, or return its already-recorded terminal outcome.

        The received event, the domain events and the applied marker commit in
        one transaction; a stale or refused command commits only its received
        and rejected events, also atomically. Replaying an applied (or parked)
        command is a no-op."""
        with self.store.lock:
            existing = self._existing(request.command_id)
            if existing is not None:
                return existing
            try:
                if not request.actor.strip():
                    raise ValueError(f"command {request.command_id} has no person actor")
                self._apply_in_change(request)
            except StaleVersion as error:
                return self._reject(request, "parked", self._stale_reason(error))
            except (NotFound, Conflict) as error:
                return self._reject(request, "parked", str(error))
            except ValueError as error:
                return self._reject(request, "rejected", str(error))
            return CommandOutcome.applied(request.command_id)

    def _existing(self, command_id: str) -> CommandOutcome | None:
        row = self.events.command_resolution(command_id)
        if row is None:
            return None
        if row["event_type"] == "applied":
            return CommandOutcome.applied(command_id)
        payload = json.loads(str(row["payload"]))
        outcome = str(payload.get("outcome") or "rejected")
        return CommandOutcome(command_id=command_id, outcome=outcome, reason=str(payload.get("reason") or ""))

    @staticmethod
    def _stale_reason(error: StaleVersion) -> str:
        return f"stale version {error.base}"

    def _apply_in_change(self, request: CommandRequest) -> None:
        with self.store.change(
            actor=request.actor,
            note=f"apply command {request.command_id}",
            command_id=request.command_id,
        ) as change:
            self._ensure_received(change, request)
            self._dispatch(change, request)

    def _dispatch(self, change: Any, request: CommandRequest) -> None:
        if request.kind.startswith("page."):
            PageCommands(change, request).run()
        elif request.kind in ("item.story", "identity.decide"):
            ItemCommands(change, request).run()
        elif request.kind in ("document.review", "document.reopen"):
            DocumentCommands(change, request).run()
        else:
            raise ValueError(f"unknown command kind: {request.kind!r}")

    def _reject(self, request: CommandRequest, outcome: str, reason: str) -> CommandOutcome:
        actor = request.actor.strip() or "sync"
        with self.store.change(actor=actor, note=f"reject command {request.command_id}") as change:
            self._ensure_received(change, request)
            # lucidlint: ignore record-shape the command/rejected event payload wire
            event = change.append(
                entity_kind="command",
                entity_id=request.command_id,
                event_type="rejected",
                entity_version=None,
                payload=json.dumps({"outcome": outcome, "reason": reason}, sort_keys=True),
            )
            CommandProjection(change.connection).replay(event)
        return CommandOutcome(command_id=request.command_id, outcome=outcome, reason=reason)

    def _ensure_received(self, change: Any, request: CommandRequest) -> None:
        if self.events.command_received(request.command_id):
            return
        # lucidlint: ignore record-shape the command/received event payload wire
        payload = json.dumps(
            {
                "kind": request.kind,
                "target_id": request.target_id,
                "base_version": request.base_version,
                "payload": request.payload,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        event = change.append(
            entity_kind="command",
            entity_id=request.command_id,
            event_type="received",
            entity_version=None,
            payload=payload,
        )
        CommandProjection(change.connection).replay(event)
