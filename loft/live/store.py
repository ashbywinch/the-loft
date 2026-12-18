"""The live store facade — the one public write and read seam.

TECHSPEC/08 §19.3: `with store.change(actor=...) as change:` is the only
write path; `store.people` reads current state; `rebuild_people` proves the
projection is derived. A2 exposes people and content only.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path
from typing import ClassVar, Self

from loft.live import item_row, person_row
from loft.live.accounts import Accounts
from loft.live.aliases import Aliases
from loft.live.batch_row import BatchPayload, BatchProjection
from loft.live.batches import Batches
from loft.live.change import Change, ChangeContext
from loft.live.claim_row import ClaimPayload, ClaimProjection
from loft.live.claims import Claims
from loft.live.command_row import CommandProjection
from loft.live.commands import Commands
from loft.live.content import ContentStore
from loft.live.database import LiveDatabase
from loft.live.document_row import DocumentPayload, DocumentProjection
from loft.live.documents import Documents
from loft.live.event import event_hash
from loft.live.identities import Identities
from loft.live.identity import ORG, PLACE, RELATIONSHIP, THEME, Collection, Kind
from loft.live.identity.merge import MergePayload
from loft.live.items import ItemPayload, Items
from loft.live.job_row import JobProjection, JobState
from loft.live.jobs import Jobs
from loft.live.outbox import CommandApplier, CommandOutcome, CommandRequest
from loft.live.page_row import PageProjection
from loft.live.pages import PagePayload, Pages
from loft.live.people import People
from loft.live.person_row import RowPosition
from loft.live.review_row import ReviewProjection, ReviewRow, SessionPayload
from loft.live.reviews import Reviews
from loft.live.search import SearchIndex
from loft.live.sync_cursor import SyncCursor
from loft.live.tables import (
    AliasesTable,
    AssetsTable,
    BatchesTable,
    ClaimsTable,
    CommandsTable,
    DocumentPagesTable,
    DocumentsTable,
    EventsTable,
    ItemAssetsTable,
    ItemContentTable,
    ItemRefsTable,
    ItemsTable,
    JobsTable,
    OrgsTable,
    PageRowLinksTable,
    PageRowsTable,
    PagesTable,
    PeopleTable,
    PersonResidencesTable,
    PlacesTable,
    ReadingsTable,
    RelationshipsTable,
    ReviewDecisionsTable,
    ReviewMessagesTable,
    ReviewSessionsTable,
    RowAdjustmentsTable,
    RowChecksTable,
    ScansTable,
    ThemeItemsTable,
    ThemesTable,
    WithdrawalsTable,
)
from loft.live.withdrawal import Withdrawal, Withdrawals
from loft.records.records import Person


# lucidlint: ignore latent-class TECHSPEC §19.3 the one facade; a rebuild and its reads share the connection
class LiveStore:
    """The SQLite live store: one connection, one writer, one change at a time."""

    IDENTITY_KINDS: tuple[Kind, ...] = (PLACE, ORG, THEME, RELATIONSHIP)

    # every event kind the rebuild projects; a kind absent here has no
    # projector and fails the rebuild by name (TECHSPEC/05 §18.12.17)
    PROJECTED_KINDS: ClassVar[tuple[str, ...]] = (
        "person",
        "place",
        "org",
        "theme",
        "relationship",
        "item",
        "document",
        "page",
        "batch",
        "review_session",
        "claim",
        "job",
        "withdrawal",
        "command",
    )

    def __init__(self, database: LiveDatabase, app_version: str) -> None:
        self.database: LiveDatabase = database
        self.app_version: str = app_version
        self.lock: threading.RLock = threading.RLock()
        content = ContentStore(database.connection)
        self.accounts: Accounts = Accounts(database.connection, lock=self.lock)
        self.people: People = People(database.connection)
        self.items: Items = Items(database.connection, content)
        self.reviews: Reviews = Reviews(database.connection, content)
        self.batches: Batches = Batches(database.connection)
        self.pages: Pages = Pages(database.connection, content)
        self.documents: Documents = Documents(database.connection)
        self.claims: Claims = Claims(database.connection, content)
        self.commands: Commands = Commands(database.connection)
        self.jobs: Jobs = Jobs(database.connection)
        self.places: Collection = Collection(database.connection, PLACE)
        self.orgs: Collection = Collection(database.connection, ORG)
        self.themes: Collection = Collection(database.connection, THEME)
        self.relationships: Collection = Collection(database.connection, RELATIONSHIP)
        self.aliases: Aliases = Aliases(database.connection)
        self.identities: Identities = Identities(self)
        self.content: ContentStore = content
        self.search: SearchIndex = SearchIndex(self)
        self.withdrawals: Withdrawals = Withdrawals(database.connection)
        self.sync_cursor: SyncCursor = SyncCursor(database.connection)
        self.message_cursor: SyncCursor = SyncCursor(database.connection, name="messages_through")
        self.command_applier: CommandApplier = CommandApplier(self)

    @classmethod
    def create(cls, path: Path, *, app_version: str) -> Self:
        return cls(LiveDatabase.create(path, app_version=app_version), app_version)

    @classmethod
    def in_memory(cls, *, app_version: str) -> Self:
        """The live store over a fresh in-memory database — the tests' store.

        The same engine, schema and transaction semantics as `create`, with no
        file. Tests that need the file path (WAL, persistence, `VACUUM INTO`) use
        `create`; everything else uses this and stays hermetic."""
        return cls(LiveDatabase.in_memory(app_version=app_version), app_version)

    @classmethod
    def open(cls, path: Path, *, app_version: str) -> Self:
        return cls(LiveDatabase.open(path), app_version)

    @property
    def connection(self) -> sqlite3.Connection:
        return self.database.connection

    def change(self, *, actor: str, note: str = "", command_id: str | None = None) -> Change:
        return Change(
            ChangeContext(connection=self.connection, lock=self.lock),
            actor=actor,
            app_version=self.app_version,
            note=note,
            command_id=command_id,
        )

    def withdraw(self, change_id: str, *, reason: str, actor: str, force: bool = False) -> Withdrawal:
        """Undo one change with later events, then replay the projections.

        The write is the compensation events and the marker in one change; the
        projections are derived, so they are replayed from the log rather than
        edited (TECHSPEC/05 §18.7)."""
        with self.change(actor=actor, note=f"withdraw {change_id}") as change:
            withdrawal = change.withdrawals.of_change(change_id, reason=reason, force=force)
        self.rebuild_all()
        return withdrawal

    def withdraw_release(self, app_version: str, *, reason: str, actor: str, force: bool = False) -> Withdrawal:
        """Undo every change one build made, as one compensation change."""
        with self.change(actor=actor, note=f"withdraw release {app_version}") as change:
            withdrawal = change.withdrawals.of_release(app_version, reason=reason, force=force)
        self.rebuild_all()
        return withdrawal

    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def events_for(self, entity_id: str, *, entity_kind: str = "person") -> list[dict]:
        rows = EventsTable(self.connection).for_entity(entity_kind, entity_id)
        return [dict(row) for row in rows]

    def verify_chain(self) -> tuple[str, ...]:
        """Recompute every event's hash and its per-entity previous link."""
        findings: list[str] = []
        heads: dict[tuple[str, str], str] = {}
        for row in EventsTable(self.connection).all_by_seq():
            event = dict(row)
            key = (event["entity_kind"], event["entity_id"])
            if event["hash"] != event_hash(event):
                findings.append(f"event {event['event_id']} hash does not match")
            if event["prev_hash"] != heads.get(key):
                findings.append(f"event {event['event_id']} prev_hash does not match the entity's head")
            heads[key] = event["hash"]
        return tuple(findings)

    def rebuild_people(self) -> None:
        """Drop the person projection (and the person aliases) and replay its events in seq order."""
        PersonResidencesTable(self.connection).clear()
        PeopleTable(self.connection).clear()
        aliases = AliasesTable(self.connection)
        aliases.delete_kind("person")
        projection = person_row.PersonProjection(self.connection)
        for row in EventsTable(self.connection).for_kind("person"):
            event = dict(row)
            if event["entity_version"] is None:
                continue
            if event["event_type"] == "deleted":
                projection.delete(event["entity_id"])
                continue
            payload = json.loads(event["payload"])
            if event["event_type"] in ("merged", "unmerged"):
                merge = MergePayload.from_dict(payload)
                person = Person.from_dict(merge.record)
                if event["event_type"] == "merged":
                    aliases.replace(("person", event["entity_id"], "person", merge.merged_into, int(event["seq"])))
                else:
                    aliases.delete_alias("person", event["entity_id"])
            else:
                person = Person.from_dict(payload)
            current = projection.get(person.id)
            projection.write(
                person,
                person_row.RowPosition(
                    version=int(event["entity_version"]),
                    event_no=int(event["event_no"]),
                    event_seq=int(event["seq"]),
                    updated_at=event["recorded_at"],
                ),
                base=current.version if current is not None else None,
            )

    def rebuild_items(self) -> None:
        """Drop the item projections (and the asset catalog) and replay their events."""
        for table in (
            ItemRefsTable(self.connection),
            ItemAssetsTable(self.connection),
            ItemContentTable(self.connection),
            ItemsTable(self.connection),
            AssetsTable(self.connection),
        ):
            table.clear()
        projection = item_row.ItemProjection(self.connection)
        for row in EventsTable(self.connection).for_kind("item"):
            event = dict(row)
            if event["entity_version"] is None:
                continue
            payload = ItemPayload.from_dict(json.loads(event["payload"]))
            item = payload.item
            catalog = tuple(replace(record, event_seq=event["seq"]) for record in payload.assets)
            projection.write(
                item_row.ItemState(
                    item=replace(item, version=int(event["entity_version"])),
                    position=RowPosition(
                        version=int(event["entity_version"]),
                        event_no=int(event["event_no"]),
                        event_seq=int(event["seq"]),
                        updated_at=event["recorded_at"],
                    ),
                    refs=item_row.ItemRow.refs(item),
                    assets=item_row.ItemRow.assets(item, catalog),
                    contents=tuple(payload.content.values()),
                    catalog=catalog,
                ),
                base=projection.current_version(item.id),
            )

    def rebuild_reviews(self) -> None:
        """Drop the review projections and replay the session events."""
        for table in (
            ReviewMessagesTable(self.connection),
            ReviewDecisionsTable(self.connection),
            ReviewSessionsTable(self.connection),
        ):
            table.clear()
        projection = ReviewProjection(self.connection)
        for row in EventsTable(self.connection).for_kind("review_session"):
            event = dict(row)
            if event["entity_version"] is None:
                continue
            session_payload = SessionPayload.from_dict(json.loads(event["payload"]))
            session, thinking = session_payload.session, session_payload.thinking
            projection.write(
                ReviewRow.build(session, thinking),
                RowPosition(
                    version=int(event["entity_version"]),
                    event_no=int(event["event_no"]),
                    event_seq=int(event["seq"]),
                    updated_at=event["recorded_at"],
                ),
                base=projection.current_version(session.id),
            )

    def rebuild_pipeline(self) -> None:
        """Drop the pipeline projections and replay the batch/page/document events."""
        for table in (
            DocumentPagesTable(self.connection),
            DocumentsTable(self.connection),
            RowAdjustmentsTable(self.connection),
            RowChecksTable(self.connection),
            PageRowLinksTable(self.connection),
            PageRowsTable(self.connection),
            ReadingsTable(self.connection),
            PagesTable(self.connection),
            ScansTable(self.connection),
            BatchesTable(self.connection),
        ):
            table.clear()
        batches = BatchProjection(self.connection)
        pages = PageProjection(self.connection)
        documents = DocumentProjection(self.connection)
        for row in EventsTable(self.connection).for_kinds("batch", "page", "document"):
            event = dict(row)
            if event["entity_version"] is None:
                continue
            payload = json.loads(event["payload"])
            position = RowPosition(
                version=int(event["entity_version"]),
                event_no=int(event["event_no"]),
                event_seq=int(event["seq"]),
                updated_at=event["recorded_at"],
            )
            if event["entity_kind"] == "batch":
                batch_payload = BatchPayload.from_dict(payload)
                batches.write(batch_payload, position, base=batches.current_version(batch_payload.batch.batch_id))
            elif event["entity_kind"] == "page":
                bundle = PagePayload.from_dict(payload).bundle(self.content, int(event["entity_version"]))
                pages.write(
                    bundle,
                    position,
                    base=pages.current_version(bundle.page.page_id),
                )
            else:
                document_bundle = DocumentPayload.from_dict(payload).bundle(int(event["entity_version"]))
                documents.write(
                    document_bundle,
                    position,
                    base=documents.current_version(document_bundle.document.document_id),
                )

    def rebuild_claims(self) -> None:
        """Drop the review queue and replay the claim events (C1)."""
        ClaimsTable(self.connection).clear()
        claims = ClaimProjection(self.connection)
        for row in EventsTable(self.connection).for_kinds("claim"):
            payload = ClaimPayload.from_dict(json.loads(row["payload"]))
            claims.write(payload.claim, int(row["seq"]))

    def rebuild_identities(self) -> None:
        """Drop places/orgs/themes/relationships (and theme items, and their
        aliases) and replay them."""
        for table in (
            ThemeItemsTable(self.connection),
            PlacesTable(self.connection),
            OrgsTable(self.connection),
            ThemesTable(self.connection),
            RelationshipsTable(self.connection),
        ):
            table.clear()
        aliases = AliasesTable(self.connection)
        kinds = {kind.entity_kind: kind for kind in self.IDENTITY_KINDS}
        for kind in self.IDENTITY_KINDS:
            aliases.delete_kind(kind.entity_kind)
        for row in EventsTable(self.connection).for_kinds("place", "org", "theme", "relationship"):
            event = dict(row)
            if event["entity_version"] is None:
                continue
            kind = kinds[event["entity_kind"]]
            collection = getattr(self, kind.name)
            if event["event_type"] == "deleted":
                kind.delete(self.connection, event["entity_id"])
                continue
            payload = json.loads(event["payload"])
            if event["event_type"] in ("merged", "unmerged"):
                merge = MergePayload.from_dict(payload)
                if event["event_type"] == "merged":
                    aliases.replace(
                        (
                            kind.entity_kind,
                            event["entity_id"],
                            kind.entity_kind,
                            merge.merged_into,
                            int(event["seq"]),
                        )
                    )
                else:
                    aliases.delete_alias(kind.entity_kind, event["entity_id"])
                record = kind.from_payload(merge.record)
            else:
                record = kind.from_payload(payload)
            collection.project(
                record,
                version=int(event["entity_version"]),
                position=RowPosition(
                    version=int(event["entity_version"]),
                    event_no=int(event["event_no"]),
                    event_seq=int(event["seq"]),
                    updated_at=event["recorded_at"],
                ),
            )

    def rebuild_jobs(self) -> None:
        """Drop the operational jobs projection and replay its events."""
        JobsTable(self.connection).clear()
        projection = JobProjection(self.connection)
        for row in EventsTable(self.connection).for_kind("job"):
            event = dict(row)
            job = JobState.from_dict(json.loads(event["payload"]))
            projection.write(
                job,
                RowPosition(
                    version=0,
                    event_no=int(event["event_no"]),
                    event_seq=int(event["seq"]),
                    updated_at=event["recorded_at"],
                ),
            )

    def rebuild_commands(self) -> None:
        """Drop the outbox rows and replay the command events (C5e-vi)."""
        CommandsTable(self.connection).clear()
        projection = CommandProjection(self.connection)
        for row in EventsTable(self.connection).for_kind("command"):
            projection.replay(dict(row))

    def rebuild_withdrawals(self) -> None:
        """Drop the withdrawal markers and replay their events — the marker is
        a projection of the `withdrawn` events (TECHSPEC/05 §18.7)."""
        table = WithdrawalsTable(self.connection)
        table.clear()
        for row in EventsTable(self.connection).for_kind("withdrawal"):
            event = dict(row)
            table.insert(Withdrawal.from_payload(str(event["payload"]), event_seq=int(event["seq"])).row())

    def _require_projectors(self) -> None:
        """A kind with no projector fails the rebuild — never silently skipped."""
        missing = EventsTable(self.connection).kinds() - set(self.PROJECTED_KINDS)
        if missing:
            names = ", ".join(repr(kind) for kind in sorted(missing))
            raise RuntimeError(f"no projector for event kind(s) {names} — the rebuild cannot skip it")

    def rebuild_all(self) -> None:
        """Replay every projection from the event log — the rebuild gate.

        One transaction and the writer's lock: a replay that dies part-way
        must leave the projections as they were, never half-emptied, and no
        reader may see the emptied tables mid-replay."""
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                self._require_projectors()
                self.rebuild_identities()
                self.rebuild_people()
                self.rebuild_items()
                self.rebuild_reviews()
                self.rebuild_pipeline()
                self.rebuild_claims()
                self.rebuild_commands()
                self.rebuild_withdrawals()
                self.rebuild_jobs()
                self.search.rebuild()
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise

    def apply_command(self, request: CommandRequest) -> CommandOutcome:
        """Apply one remote command through the write seam (idempotent)."""
        return self.command_applier.apply(request)

    def applied_through(self) -> int:
        """The highest outbox cursor this laptop has applied."""
        with self.lock:
            return self.sync_cursor.read()

    def advance_applied_through(self, seq: int) -> int:
        """Advance the outbox cursor monotonically after a command's result."""
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = self.sync_cursor.advance(seq)
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")
            return cursor

    def messages_through(self) -> int:
        """The highest D1 message row this laptop has mirrored."""
        with self.lock:
            return self.message_cursor.read()

    def advance_messages_through(self, seq: int) -> int:
        """Advance the D1 message mirror cursor monotonically."""
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = self.message_cursor.advance(seq)
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")
            return cursor

    def close(self) -> None:
        self.database.close()
