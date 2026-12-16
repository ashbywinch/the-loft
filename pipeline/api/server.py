"""The archive's one server — FastAPI (houses parity).

Serves the app (no-cache) and the contribution API. The move from the
hand-rolled http.server handler was forced by the auth bug class it kept
breeding: FastAPI decodes query parameters (the percent-encoded auth code),
parses cookies and JSON bodies, and issues redirects — every one of those
was hand-reimplemented wrong at least once.

The archive's data is the private layer: /data/* 401s
without a signed-in session; the app shell stays public so the gate loads.
The capture API (assess/save/delete) requires the session and mints the
narrator from it — never from a client-claimed name.
"""

from __future__ import annotations

import contextlib
import json
import logging
import socket
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from document.document import Document
from document.row_adjustments import RowAdjustments
from document.stages import PageStatus
from loft.live.batch_row.page_id_of import page_id_of
from loft.live.compat import CompatibilityExport, legacy_person
from loft.live.compat_documents import BoundariesCompatibility
from loft.live.compat_items import ItemCompatibility
from loft.live.compat_pages import PageCompatibility
from loft.live.compat_reviews import ImportsCompatibility
from loft.live.document_writes import DocumentWrites
from loft.live.errors import Conflict, LiveError
from loft.live.export.archive_view import ArchiveView
from loft.live.import_identity import sync_from_archive
from loft.live.import_items import ImportSources, sync_items
from loft.live.import_reviews import sync_reviews
from loft.live.item_writes import ItemWrites
from loft.live.operational.continuity_file import write_continuity
from loft.live.operational.last_verified import Continuity, ContinuityWire
from loft.live.outbox import CommandRequest
from loft.live.page_writes import PageWrites
from loft.live.paths import read_database_enabled
from loft.live.review_row import MirroredMessage
from loft.live.review_writes import ReviewWrites
from pipeline.api import auth
from pipeline.api.answer_response import AnswerResponse
from pipeline.api.approval import ApprovalContext, DocumentFacts, approve_page
from pipeline.api.assess_answer import AssessAnswer
from pipeline.api.assess_request import AssessRequest
from pipeline.api.batch_drafts_answer import BatchDraftsAnswer
from pipeline.api.claims_answer import ClaimsAnswer
from pipeline.api.confirmation_answer import ConfirmationAnswer
from pipeline.api.confirmation_request import ConfirmationRequest
from pipeline.api.delete_request import DeleteRequest
from pipeline.api.device_poll_reply import DevicePollReply
from pipeline.api.device_poll_request import DevicePollRequest
from pipeline.api.device_start_answer import DeviceStartAnswer
from pipeline.api.error_answer import ErrorAnswer
from pipeline.api.family import family_members, malformed_members
from pipeline.api.health_answer import HealthAnswer
from pipeline.api.identify_answer import IdentifyAnswer
from pipeline.api.identify_decide_answer import IdentifyDecideAnswer, receipt
from pipeline.api.identify_decide_request import IdentifyDecideRequest
from pipeline.api.login_answer import LoginAnswer
from pipeline.api.me_answer import MeAnswer
from pipeline.api.mirror_message_answer import MirrorMessageAnswer
from pipeline.api.narrator import Narrator
from pipeline.api.ok_answer import OkAnswer
from pipeline.api.page_processing_answer import PageProcessingAnswer
from pipeline.api.page_review_state import (
    LinksRequest,
    PageReviewStateAnswer,
    ReviewTarget,
    TicksRequest,
)
from pipeline.api.rate_limiter import RateLimiter
from pipeline.api.received_request import ReceivedRequest
from pipeline.api.review_decide_answer import ReviewDecideAnswer
from pipeline.api.review_decide_request import ReviewDecideRequest
from pipeline.api.review_item import ReviewItem
from pipeline.api.review_message_request import ReviewMessageRequest
from pipeline.api.review_start_answer import ReviewStartAnswer
from pipeline.api.review_start_request import ReviewStartRequest
from pipeline.api.review_text_answer import ReviewTextAnswer
from pipeline.api.review_text_request import ReviewTextRequest
from pipeline.api.review_view import ReviewView
from pipeline.api.rotate_page_request import RotatePageRequest
from pipeline.api.row_adjustments_answer import RowAdjustmentsAnswer
from pipeline.api.save_answer import SaveAnswer
from pipeline.api.save_request import SaveRequest
from pipeline.api.service_token import ServiceToken
from pipeline.api.session_user import SessionUser
from pipeline.api.sync import (
    BATCH_ID,
    BatchReadings,
    Outbox,
    agreed_text,
    apply_row_adjustments,
    demote_stale_jobs,
    document_readiness,
    draft_payloads,
    identify_document,
    migrate_job_states,
    page_job_state,
    pages_pending,
    record_confirmation,
    reprocess_page_transcription,
    rotate_page,
    safe_page_name,
    set_page_job,
)
from pipeline.api.text_gzip import TextGZipMiddleware
from pipeline.artefacts import BatchArtefacts
from pipeline.identify import DocumentRecords, IdentificationError, document_claims
from pipeline.model.ai_client import AIClient
from pipeline.registry import RegistryError, list_batches, load_batch
from pipeline.rows.rows import Rows
from tools import memory, review
from tools.archive import Archive, ArchiveError
from tools.atomic import atomic_write
from tools.decision_basis import DecisionBasis
from tools.loft_paths import LoftPaths
from tools.memory import ElicitationError, Knowledge
from tools.projection import Projection, ProjectionFiles
from tools.records import Item, Person, Place, ReviewContext, ReviewDecision, split_content
from tools.review_verdict import ReviewVerdict
from tools.store import FileStore

if TYPE_CHECKING:
    from loft.live.protocols import BatchStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServerConfig:
    """The server's construction dependencies — the store, the model client,
    and the directories the app binds. The group travels together into
    build_app, create_server, and Server (docs/coding-standards.md: a group
    that travels together is a type)."""

    store: FileStore
    data_dir: Path
    client: AIClient | None
    app_dir: Path
    work_dir: Path | None = None
    outbox: Outbox | None = None
    registry_dir: Path | None = None
    live: BatchStore | None = None


def _review_item_text(archive: Archive, item: Item, person_id: str, needles: tuple[str, ...]) -> str | None:
    """The item's text that can attest the person, or None.

    The metadata pass says "maybe" for a mention that is not in the structured
    refs; settle it with a bounded FIRST-CHUNK transcription read (4 KiB, never
    the whole file) before skipping — an item whose ONLY mention lives in the
    verbatim text must still reach the model. The transcription is the evidence,
    never the sidecar's summary."""
    involved = person_id in [ref.id for ref in item.people_refs]
    story = str(item.raw.get("story") or "").strip()
    if involved or any(needle in story.lower() for needle in needles):
        transcription = archive.read_content(item.id, "transcription.txt") or ""
        return transcription or story
    transcription = archive.read_content_prefix(item.id, "transcription.txt", Server.TRANSCRIPTION_PREFIX_BYTES) or ""
    if not any(needle in transcription.lower() for needle in needles):
        return None
    return transcription


@dataclass(frozen=True)
class BootstrapAnswer:
    """The app's one boot read: identity and the projection files."""

    me: dict[str, Any]
    index: dict[str, Any]
    people: dict[str, Any]
    places: dict[str, Any]
    themes: dict[str, Any]
    imports: dict[str, Any]
    continuity: ContinuityWire | None = None


@dataclass(frozen=True)
class ApprovalsAnswer:
    """The per-page approval's answer: the page, its item and the walk's state."""

    batch_id: str
    page: str
    item_id: str | None
    document_complete: bool
    pages_approved: int
    pages_total: int


def _review_items(archive: Archive, person: Person, person_id: str) -> tuple[ReviewItem, ...]:
    """The items that can attest this person — the metadata pass first, then a
    bounded first-chunk transcription read for the maybe-matches, so an item
    whose only mention lives in the verbatim text still reaches the model."""
    # the investigation needs the attested facts the Knowledge conversion drops
    # — the raw people, the recorded items' texts and the family edges, typed
    # as the ReviewContext. The projection carries the VERBATIM transcription
    # when the item has one; the sidecar's story is the archival summary. The
    # name needles are lowered once and matched against lowered text (OCR and
    # captured text differ in case, and a differently-cased mention must not
    # hide the attesting document).
    needles = tuple(name.lower() for name in (person.name, person.name.split()[0]))
    items: list[ReviewItem] = []
    for item_id in archive.item_ids():
        item = archive.get_item(item_id)
        if item is None or item.status != "catalogued":
            continue
        item_text = _review_item_text(archive, item, person_id, needles)
        if not item_text:
            continue
        items.append(
            ReviewItem(
                id=item_id,
                title=item.title,
                story=item_text,
                # Rule L: a draft transcription is machine-read and unverified
                # — its sentences are never the document's own words; the model
                # must know which texts are drafts so it never quotes one as
                # verified evidence
                transcription_status=item.raw.get("transcription_status"),
                people=[ref.id for ref in item.people_refs],
            )
        )
    return tuple(items)


def _review_message(result: ReviewVerdict, person: Person) -> str:
    """The assistant's line for this verdict: the contradiction surfaces first,
    then the off-topic steer, else the assistant's own message — never an empty
    line the family never saw."""
    contradiction = result.contradiction.found == "true"
    if contradiction:
        # the contradiction surfaces before anything else — an off-topic
        # verdict that also flags one must not let the steer hide it
        message = f"That doesn't match the records — {result.contradiction.detail}. Which is right?"
    elif result.relevant == "false":
        message = review.steer_message(person, result.note)
    else:
        # never persist an empty assistant line the family never saw
        message = result.rendered().strip() or "Thank you — that's noted."
    return message


# The route closures ARE the FastAPI registration idiom — DI'd deps are
# explicit parameters, not hidden state. The module's `closures` ignore in
# .lucidlint.toml is the one policy entry; no per-site marker here.


def _drop_from_projection(item_id: str, *, data_dir: Path) -> None:
    index_path = data_dir / ProjectionFiles.INDEX
    if not index_path.exists():
        return
    index = json.loads(index_path.read_text(encoding="utf-8"))
    before = len(index.get("items", []))
    index["items"] = [it for it in index.get("items", []) if it["id"] != item_id]
    if len(index["items"]) != before:
        atomic_write(index_path, json.dumps(index, indent=1, ensure_ascii=False))


def _refresh_projection(
    story: Item,
    new_people: tuple[Person, ...],
    new_places: tuple[Place, ...],
    *,
    data_dir: Path,
) -> None:
    """The derived cache (app/data): merge the story and any proposed
    records. Idempotent by id — re-running a save never duplicates."""
    index_path = data_dir / ProjectionFiles.INDEX
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
        items = [it for it in index.get("items", []) if it["id"] != story.id]
        items.append(story.to_dict())
        items.sort(key=lambda it: it["date"])
        index["items"] = items
        atomic_write(index_path, json.dumps(index, indent=1, ensure_ascii=False))
    _merge_records(filename="people.json", key="people", records=new_people, data_dir=data_dir)
    _merge_records(filename="places.json", key="places", records=new_places, data_dir=data_dir)


def _merge_records(filename: str, key: str, records: tuple[Person | Place, ...], *, data_dir: Path) -> None:
    if not records:
        return
    path = data_dir / filename
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {key: []}
    known = {r["id"] for r in data.get(key, [])}
    data[key] = data.get(key, []) + [r.to_dict() for r in records if r.id not in known]
    atomic_write(path, json.dumps(data, indent=1, ensure_ascii=False))


class _UnauthorizedError(Exception):
    """The auth boundary is absent — the app's handler renders the one 401."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message: str = message


def _require_signed_in[T](get: Callable[[Request], T | None], request: Request, *, message: str) -> T:
    """The signed-in value the getter returns, or the 401 the app's handler
    renders — the auth boundary is the absent case, and a stand-in would hide
    it (docs/coding-standards.md)."""
    value = get(request)
    if value is None:
        raise _UnauthorizedError(message)
    return value


def _refusal(status_code: int, refusal: Exception | str) -> JSONResponse:
    """A route's refusal as the client reads it: the error answer's wire
    record under the route's status. One envelope for every failed request,
    so the shape (`ok` false + the reason the family sees) has one home; a
    raised error refuses with its own message."""
    return JSONResponse(ErrorAnswer(str(refusal)).to_dict(), status_code=status_code)


# lucidlint: ignore record-shape the drafts wire; the same payload draft_payloads builds
def _file_draft_documents(
    record: Any,
    raw_documents: list[dict[str, Any]],
    readings: BatchReadings,
) -> list[dict[str, Any]]:
    """The file-archive fallback's review documents: only text documents and
    their TEXT pages, with the registry boundary's status and facts laid over
    the grouping's draft and the row-check readiness derived from the files."""
    by_pages = {tuple(boundary.pages): boundary for boundary in (record.boundaries or [])}
    documents: list[dict[str, Any]] = []
    for document in raw_documents:
        texts = document.get("texts") or {}
        if not texts:
            continue
        text_pages = [page for page in document.get("pages", []) if page in texts]
        pages_ready = [
            page
            for page in text_pages
            if readings.page_status(page) in (PageStatus.ROWS_ADJUSTED, PageStatus.TRANSCRIPTS_PROPOSED)
        ]
        boundary = by_pages.get(tuple(document.get("pages", [])))
        boundary_fields = boundary.to_dict() if boundary is not None else {}
        boundary_status = boundary.status if boundary is not None else None
        documents.append(
            {
                **document,
                **boundary_fields,
                "pages": text_pages,
                "status": boundary_status or Document.DRAFT,
                "pages_ready": pages_ready,
                "ready": bool(text_pages) and len(pages_ready) == len(text_pages),
            }
        )
    return documents


@dataclass
class _Routes:
    """The app plus the build's bound collaborators — the store, the client
    and the directories — with the shared read helpers and one registration
    method per surface group."""

    REQUEST_BODY_CAP: ClassVar[int] = 4 * 1024 * 1024

    app: FastAPI
    archive: Archive
    live: BatchStore | None
    client: AIClient | None
    data_dir: Path
    work_dir: Path
    registry_dir: Path
    outbox: Outbox
    reprocess: Callable[[str, str], None] | None
    read_db: bool
    service_token: ServiceToken

    @staticmethod
    def session_user(
        request: Request,
    ) -> SessionUser | None:
        return auth.session_user_from_cookie(request.cookies.get(auth.GoogleOAuth.COOKIE_NAME))

    def account_for(self, session: SessionUser) -> Any:
        """The mirror account behind the session, when the live store is bound."""
        if self.live is None:
            return None
        return self.live.accounts.for_email(session.email)

    def person_for(self, session: SessionUser) -> str | None:
        """The person the signed-in account resolves to. With the live store
        the accounts mirror is the authority; without it the file-archive
        fallback matches the person's email."""
        if self.live is not None:
            account = self.account_for(session)
            return account.person_id if account is not None and account.disabled_at is None else None
        return auth.person_for_email(self.archive, session.email)

    def is_family_member(self, session: SessionUser) -> bool:
        """Whether the account may read the archive: the live mirror's active
        invitations, or the configured family list in file-archive mode."""
        if self.live is not None:
            account = self.account_for(session)
            return account is not None and account.disabled_at is None
        return auth.is_family(session)

    def me_answer(self, session: SessionUser | None) -> MeAnswer:
        """The identity answer, resolved through the live accounts mirror when
        one is bound."""
        if self.live is not None:
            return auth.me_payload(
                self.archive,
                session,
                resolve_via_accounts=True,
                account=self.account_for(session) if session is not None else None,
            )
        return auth.me_payload(self.archive, session)

    def narrator(self, request: Request) -> Narrator | None:
        """The signed-in narrator — the verified session's person. The
        capture API never trusts a client-claimed name."""
        session = self.session_user(request)
        if not session:
            return None
        person_id = self.person_for(session)
        people = self.archive.get_identity("people") if person_id else None
        person = next((p for p in people.people if p.id == person_id), None) if people else None
        name = person.name if person else session.name
        return Narrator(email=session.email, name=name, person=person_id, who=name)

    def knowledge(
        self,
    ) -> Knowledge:
        return Knowledge.from_projection(
            people=self.read_projection("people.json", "people"),
            places=self.read_projection("places.json", "places"),
            themes=self.read_projection(filename="themes.json", key="themes"),
            items=self.read_projection(filename=ProjectionFiles.INDEX, key="items"),
        )

    def continuity(self) -> ContinuityWire | None:
        """The last verified export, or None when no live store is bound."""
        connection = getattr(self.live, "connection", None)
        if connection is None:
            return None
        return Continuity.read(connection).wire(datetime.now(UTC))

    # lucidlint: ignore record-shape the projection's entry wire; Knowledge.from_projection names each entry (#143)
    def read_projection(self, filename: str, key: str) -> list[dict[str, Any]]:
        path = self.data_dir / filename
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8")).get(key, [])

    # lucidlint: ignore record-shape the projection file served whole; the exporter's document is the wire (#143)
    def projection_document(self, filename: str) -> dict[str, Any]:
        path = self.data_dir / filename
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def existing_ids(
        self,
    ) -> set[str]:
        ids = {it["id"] for it in self.read_projection(filename=ProjectionFiles.INDEX, key="items")}
        ids |= set(self.archive.item_ids()) | self.archive.proposed_ids()
        return ids

    def publish(self) -> None:
        """Re-publish the projection: from the live store behind the read flag,
        from the file archive otherwise (the rollback)."""
        if self.live is not None and self.read_db:
            Projection(ArchiveView(self.live, self.archive), self.data_dir).build()
        else:
            self.archive.publish(self.data_dir)
        connection = getattr(self.live, "connection", None)
        if connection is not None:
            _ = write_continuity(self.data_dir, connection, now=datetime.now(UTC))

    def _register_public_routes(self) -> None:
        """The public surface: health, the one boot read, and the internal probe."""
        app, client, data_dir, session_user, _projection_document, me_answer = (
            self.app,
            self.client,
            self.data_dir,
            self.session_user,
            self.projection_document,
            self.me_answer,
        )

        @app.get("/api/health")
        def health() -> HealthAnswer:
            return HealthAnswer(ai=client is not None)

        @app.get("/api/bootstrap")
        def bootstrap(request: Request) -> Any:
            """The app's one boot read: identity + the projection files.

            The home used to pay one auth request and five data requests; the
            round trips, not the server work, were most of its load. One
            auth-gated response removes five of them. The transcriptions are
            not here: only Item/Search/Identify fetch that file.
            """
            session = session_user(request)
            if session is None:
                return _refusal(401, "sign in to read the archive")
            if not (data_dir / ProjectionFiles.INDEX).is_file():
                # A missing projection is an operator error, not an empty archive:
                # the home must say so instead of "0 items".
                return JSONResponse(
                    {"error": "the archive projection is not published", "detail": "run loft publish"},
                    status_code=503,
                )
            return BootstrapAnswer(
                me=me_answer(session).to_dict(),
                index=_projection_document(ProjectionFiles.INDEX),
                people=_projection_document("people.json"),
                places=_projection_document("places.json"),
                themes=_projection_document("themes.json"),
                imports=_projection_document("imports.json"),
                continuity=self.continuity(),
            )

        @app.get("/internal/health")
        def internal_health() -> OkAnswer:
            """The daemon's liveness check on the service's internal surface."""
            return OkAnswer()

    def _register_auth_routes(self) -> None:
        """The sign-in flow, the session cookie and its CSRF cookie."""
        app, session_user, me_answer = self.app, self.session_user, self.me_answer
        limiter = RateLimiter()

        def _limited(request: Request) -> JSONResponse | None:
            key = request.client.host if request.client else "unknown"
            if limiter.allow(key):
                return None
            return JSONResponse({"ok": False, "error": "too many sign-in attempts — wait a minute"}, status_code=429)

        def _set_session_cookie(response: JSONResponse | RedirectResponse, user: SessionUser) -> None:
            cookie = auth.session_cookie(user)
            response.set_cookie(
                auth.GoogleOAuth.COOKIE_NAME,
                cookie,
                **auth.cookie_options().to_dict(),
            )
            response.set_cookie(
                auth.GoogleOAuth.CSRF_COOKIE_NAME,
                auth.csrf_token_from_cookie(cookie) or "",
                **auth.csrf_cookie_options().to_dict(),
            )

        @app.get("/api/auth/login", response_model=None)
        def login(request: Request) -> LoginAnswer | JSONResponse:
            limited = _limited(request)
            if limited is not None:
                return limited
            return AnswerResponse(auth.login_url())

        @app.get("/api/auth/me", response_model=None)
        def me(request: Request) -> MeAnswer | JSONResponse:
            session = session_user(request)
            logger.info("auth: /me saw %s", "a session" if session else "no session")
            return AnswerResponse(me_answer(session))

        @app.post("/api/auth/logout")
        def logout(request: Request) -> JSONResponse:
            auth.revoke_cookie(request.cookies.get(auth.GoogleOAuth.COOKIE_NAME))
            response = JSONResponse({"ok": True})
            response.delete_cookie(auth.GoogleOAuth.COOKIE_NAME, path="/")
            response.delete_cookie(auth.GoogleOAuth.CSRF_COOKIE_NAME, path="/")
            return response

        @app.get("/api/auth/callback", response_model=None)
        def callback(
            request: Request, code: str = "", state: str = "", error: str = ""
        ) -> RedirectResponse | JSONResponse:
            """Google's OAuth callback — FastAPI decodes the percent-encoded
            query."""
            limited = _limited(request)
            if limited is not None:
                return limited
            if error:
                return RedirectResponse(auth.callback_error_url(f"google:{error}"))
            user = auth.exchange_code(code, state) if code and state else None
            if user is None:
                return RedirectResponse(auth.callback_error_url("failed"))
            response = RedirectResponse(f"{auth.public_url()}/")
            _set_session_cookie(response, user)
            return response

        @app.get("/api/auth/device/start", response_model=None)
        def device_start(request: Request) -> DeviceStartAnswer | JSONResponse:
            limited = _limited(request)
            if limited is not None:
                return limited
            return AnswerResponse(auth.start_device_grant())

        @app.post("/api/auth/device/poll", response_model=None)
        def device_poll(request: Request, body: Mapping[str, Any]) -> DevicePollReply | JSONResponse:
            """The device grant's poll (headless tools; the browser uses the web
            flow). The cookie rides the complete NAVIGATION, never this response
            — the phone's network rejects fetch-carried cookies."""
            limited = _limited(request)
            if limited is not None:
                return limited
            answer = auth.poll_device_grant(DevicePollRequest.from_dict(body).state)
            if answer.status == "ok":
                return AnswerResponse(DevicePollReply.completed())
            logger.info("auth: device poll -> %s", answer.status)
            return AnswerResponse(DevicePollReply.of(answer))

        @app.get("/api/auth/device/complete")
        def device_complete(state: str = "") -> RedirectResponse:
            minted = auth.minted_session(state)
            if minted is None:
                return RedirectResponse(f"{auth.public_url()}/?auth_error=expired")
            response = RedirectResponse(f"{auth.public_url()}/")
            _set_session_cookie(response, minted)
            logger.info("auth: device complete — session cookie issued for %s", minted.email)
            return response

    def _register_capture_routes(self) -> None:
        """The memory-capture surface: assess, save and delete."""
        app, archive, client, data_dir, narrator, knowledge, existing_ids = (
            self.app,
            self.archive,
            self.client,
            self.data_dir,
            self.narrator,
            self.knowledge,
            self.existing_ids,
        )

        @app.post("/api/assess", response_model=None)
        def assess(request: Request, body: Mapping[str, Any]) -> AssessAnswer | JSONResponse:
            mine = narrator(request)
            # the 401 auth gate IS the absent case — a stand-in would hide the boundary
            if mine is None:
                return _refusal(401, "sign in to tell a story")
            if client is None:
                return _refusal(503, "the AI isn't configured on this server")
            fields = AssessRequest.from_dict(body)
            assessment = memory.assess(
                client,
                anchor=fields.anchor,
                who=mine.who,
                account=fields.account,
                knowledge=knowledge(),
            )
            return AnswerResponse(AssessAnswer(assessment))

        @app.post("/api/save", response_model=None)
        def save(request: Request, body: Mapping[str, Any]) -> SaveAnswer | JSONResponse:
            mine = _require_signed_in(narrator, request, message="sign in to tell a story")
            fields = SaveRequest.from_dict(body)
            # typed answers to date questions arrive as pending facts (value
            # null) — the model asserts their value/precision, the library
            # validates; offline, the pending fact stays for a person to resolve
            facts = memory.resolve_pending_facts(client, fields.facts)
            built = memory.build_story(
                request=memory.StoryRequest(
                    anchor=fields.anchor,
                    who=mine.who,  # the verified session, never the client
                    title=fields.title,
                    account=fields.account,
                    extractions=fields.extractions,
                    facts=facts,
                    status=fields.status,
                    story_id=fields.story_id,
                    chat=fields.chat,
                ),
                knowledge=knowledge(),
                existing_ids=existing_ids(),
            )
            # drafts are committed during dev: the archive
            # store holds the canonical sidecar, and the projection is refreshed
            # so the story renders in the app — idempotent, atomic. All archive
            # writes go through the archive library (docs/CONTRIBUTIONS.md). The
            # story text is primary content: it becomes a content file the
            # sidecar references, never a sidecar JSON field (archive-durability.md).
            split = split_content(built.story)
            archive.save_item(split.sidecar, content=split.content, actor=mine.person or "review")
            for person in built.new_people:
                archive.propose_person(person)
            for place in built.new_places:
                archive.propose_place(place)
            _refresh_projection(built.story, built.new_people, built.new_places, data_dir=data_dir)
            return SaveAnswer(
                id=built.story.id,
                story=built.story.to_dict(),
                people=[person.to_dict() for person in built.new_people],
                places=[place.to_dict() for place in built.new_places],
            )

        @app.post("/api/delete", response_model=None)
        def delete(request: Request, body: Mapping[str, Any]) -> OkAnswer | JSONResponse:
            """Abandon: the draft is superseded with a tombstone — append-only,
            the files stay; the newest version says deleted."""
            mine = _require_signed_in(narrator, request, message="sign in to tell a story")
            try:
                fields = DeleteRequest.from_dict(body)
            except ValueError as exc:
                return _refusal(400, str(exc))
            archive.delete_item(fields.id, fields.reason, actor=mine.person or "review")
            _drop_from_projection(fields.id, data_dir=data_dir)
            return OkAnswer()

    def _register_review_routes(self) -> None:
        """The import-review opening turn and the chat turn."""
        app, archive, live, narrator = (
            self.app,
            self.archive,
            self.live,
            self.narrator,
        )

        @app.post("/api/review/start", response_model=None)
        def review_start(request: Request, body: Mapping[str, Any]) -> ReviewStartAnswer | JSONResponse:
            """Begin a new walk of the review — the sessions' storage is
            attempt-separated: a fresh attempt starts only when
            the last is empty or finished, so a mid-walk re-render continues
            the same walk and the diagnosis never mixes attempts."""
            _require_signed_in(narrator, request, message="sign in to review the import")
            try:
                fields = ReviewStartRequest.from_dict(body)
            except ValueError as exc:
                return _refusal(400, str(exc))
            session_id = fields.session_id
            if live is not None:
                sync_reviews(live, archive)  # a session the old path wrote since startup
            try:
                archive.start_review_attempt(session_id)
            except ArchiveError as e:
                return _refusal(404, str(e))
            # the lines already recorded in the current attempt — the app
            # records its rendered opening/claim only when they're new, so a
            # mid-walk re-render never duplicates the transcript
            session_record = archive.get_review_session(session_id)
            attempt = session_record.current_attempt() if session_record else None
            messages = attempt.messages if attempt else ()
            return ReviewStartAnswer(messages=[m.text for m in messages])

        @app.post("/api/review/message", response_model=None)
        def review_message(request: Request, body: Mapping[str, Any]) -> OkAnswer | JSONResponse:
            """Record one of the app's own rendered lines (the opening, the
            claim) so the transcript is exactly what the family saw."""
            _require_signed_in(narrator, request, message="sign in to review the import")
            try:
                fields = ReviewMessageRequest.from_dict(body)
            except ValueError as exc:
                return _refusal(400, str(exc))
            if live is not None:
                sync_reviews(live, archive)
            try:
                archive.record_review_message(
                    fields.session_id, fields.role, fields.text, datetime.now(UTC).date().isoformat()
                )
            except ArchiveError as e:
                return _refusal(404, str(e))
            return OkAnswer()

    def _register_review_decide_route(self) -> None:
        """The import-review decision."""
        app, archive, live, narrator = (
            self.app,
            self.archive,
            self.live,
            self.narrator,
        )

        @app.post("/api/review/decide", response_model=None)
        def review_decide(request: Request, body: Mapping[str, Any]) -> ReviewDecideAnswer | JSONResponse:
            """The import review: one decision per proposed
            link — attested (→ confirmed, the reviewer's own verified word),
            estimated (→ estimated with the recorded basis {text, by, when}),
            pending (→ the import's guess stays proposed), delete (→ gone).
            The decision vocabulary is NOT the status vocabulary: "confirm" is
            a status, never an action."""
            mine = _require_signed_in(narrator, request, message="sign in to review the import")
            try:
                fields = ReviewDecideRequest.from_dict(body)
            except ValueError as exc:
                return _refusal(400, str(exc))
            session_id = fields.session_id
            person_id = fields.person_id
            decision = fields.decision
            basis = fields.basis
            if live is not None:
                sync_reviews(live, archive)
            # the session must exist BEFORE anything mutates — a stale session id
            # must not change the archive and then fail
            if archive.get_review_session(session_id) is None:
                return _refusal(404, f"no import session {session_id}")
            # the determination is always applied and recorded: the record's state is
            # whatever the latest one says, and the append-only chain keeps the
            # earlier ones — there is no staleness to detect. The
            # name is read before the mutation because a delete answers with the gone
            # marker, which carries no name.
            actor = mine.person or "review"
            if live is not None:
                # the flip's opening import: records the old path wrote since the
                # last decision are caught up first, and a newer DB record is
                # never regressed (REWRITE-PLAN B1)
                sync_from_archive(live, archive)
                pre_person = live.identities.person(person_id)
            else:
                people_table = archive.get_identity("people")
                pre_person = people_table.record(person_id) if people_table else None
            person_name = pre_person.name if pre_person else person_id
            try:
                record = archive.resolve_person(person_id, decision, basis, actor=actor)
            except ValueError as e:
                return _refusal(400, str(e))
            if live is not None and isinstance(record, Person):
                person_payload = legacy_person(record)
            else:
                person_payload = record.to_dict() if record is not None else None
            # the review record — the decision and the confirmation message the
            # family saw, both persisted (the transcript is the messages)
            when = datetime.now(UTC).date().isoformat()
            queue = archive.review_queue()
            archive.record_review_decision(
                session_id,
                ReviewDecision(
                    person_id=person_id,
                    decision=decision,
                    when=when,
                    basis=basis,
                    last=not queue.pending,
                ),
            )
            message = review.confirmation_message(
                person_name, decision, DecisionBasis.from_dict(basis) if basis else None
            )
            archive.record_review_message(session_id, "assistant", message, when)
            archive.refresh_import_status()  # the last pending person completes the session
            self.publish()
            # the accurate remaining count — the server's post-decision truth
            # (the client's projection is stale until reload; the count must
            # always be right, user)
            return ReviewDecideAnswer(person=person_payload, message=message, pending=len(queue.pending))

    def _register_review_text_route(self) -> None:
        """The free-text review against the claim."""
        app, archive, client, live, narrator = (
            self.app,
            self.archive,
            self.client,
            self.live,
            self.narrator,
        )

        @app.post("/api/review/text", response_model=None)
        def review_text(request: Request, body: Mapping[str, Any]) -> ReviewTextAnswer | JSONResponse:
            """The reviewer's free text vs the exact claim under review: the
            relevance check — on-topic (the answer addresses
            the proposed record and is recorded verbatim) or off-topic (the
            chat names the mismatch and steers back). The model never derives
            relationships — the reviewer's words are the record or nothing is."""
            mine = _require_signed_in(narrator, request, message="sign in to review the import")
            try:
                fields = ReviewTextRequest.from_dict(body)
            except ValueError as exc:
                return _refusal(400, str(exc))
            session_id = fields.session_id
            person_id = fields.person_id
            text = fields.text
            if live is not None:
                sync_reviews(live, archive)
            # the session must exist BEFORE the costly model call — a stale id
            # must not run the investigation and then 500 in the recording
            if archive.get_review_session(session_id) is None:
                return _refusal(404, f"no import session {session_id}")
            people = archive.get_identity("people")
            all_people = people.people if people else ()
            person = next((p for p in all_people if p.id == person_id), None)
            if person is None:
                return _refusal(404, f"no person {person_id}")
            if client is None:
                return _refusal(503, "the AI isn't configured on this server")
            try:
                # the model sees the whole conversation — its own reasoning and
                # speech, verbatim — so a message that re-answers an earlier
                # question is recognised. The history is the
                # conversation BEFORE this line: the investigation appends the
                # line itself, so a history that already held it would double
                # the latest message for the model
                session_record = archive.get_review_session(session_id)
                current_attempt = session_record.current_attempt() if session_record else None
                history = current_attempt.messages if current_attempt else ()
                # the family's line joins the transcript the moment it arrives —
                # the model call must not gate the record (R7/R8: the words are
                # never lost, and the transcript equals what the family saw)
                when = datetime.now(UTC).date().isoformat()
                archive.record_review_message(session_id, "user", text, when)
                items = _review_items(archive, person, person_id)
                result = review.investigate(
                    client,
                    text=text,
                    person=person,
                    who=mine.who,
                    facts=ReviewContext(
                        people=all_people,
                        items=tuple(item.to_dict() for item in items),
                        relationships=tuple(r.to_dict() for r in people.relationships) if people else (),
                    ),
                    history=history,
                )
            except ElicitationError as e:
                return _refusal(422, str(e))
            # the transcript is the MESSAGES — what the family saw:
            # the user's words (recorded BEFORE the call, so an outage never
            # loses them) and the assistant's rendered
            # words, built here, shown verbatim by the app, and stored verbatim.
            # The assistant's line also carries its THINKING — the model's raw
            # verdict, verbatim — which goes back to the model on later calls.
            # The note never reaches the user (it had been leaking into the
            # steer's parens).
            message = _review_message(result, person)
            archive.record_review_message(
                session_id,
                "assistant",
                message,
                when,
                thinking=json.dumps([step.to_dict() for step in result.trace], ensure_ascii=False),
            )
            # the response carries ONLY what the UI consumes — the model's raw
            # output, its tool trace, and the prompt texts are the model's
            # internals, never the family's (R7).
            return ReviewTextAnswer(
                message=message,
                relevant=result.relevant,
                contradiction=result.contradiction.to_dict(),
                confidence=result.confidence,
                note=result.note,
                findings=[finding.to_dict() for finding in result.findings],
                question=result.question,
            )

    def _register_middleware(self) -> None:
        """The app shell and data middleware: logging, no-cache, origin guard, the family gate."""
        app, live = self.app, self.live

        @app.middleware("http")
        async def log_shell_request(request: Request, call_next: Any) -> Any:
            # The shell's client identity is the first thing to know when a phone
            # shows a blank page; the access log alone carries no User-Agent.
            if request.url.path == "/":
                logger.info(
                    "shell: host=%r ua=%r platform=%r",
                    request.headers.get("host"),
                    request.headers.get("user-agent"),
                    request.headers.get("sec-ch-ua-platform"),
                )
            return await call_next(request)

        @app.middleware("http")
        async def app_shell_no_cache(request: Request, call_next: Any) -> Any:
            # The app code must never be heuristically cached: StaticFiles sends
            # only ETag/Last-Modified, so a browser's heuristic can keep serving
            # a stale shell. The shell + code revalidate every
            # load; the data assets (the scans) keep the default caching.
            response = await call_next(request)
            if not request.url.path.startswith("/data/"):
                response.headers["Cache-Control"] = "no-cache"
            return response

        @app.middleware("http")
        async def service_guard(request: Request, call_next: Any) -> Any:
            # The daemon's internal surface takes the bearer service token; an
            # unconfigured or wrong token is refused before any route runs.
            if request.url.path.startswith("/internal/"):
                if not self.service_token.configured:
                    return JSONResponse({"ok": False, "error": "the service token is not configured"}, status_code=503)
                if not self.service_token.authorizes(request.headers.get("authorization")):
                    return JSONResponse({"ok": False, "error": "a valid service token is required"}, status_code=401)
            return await call_next(request)

        @app.middleware("http")
        async def origin_guard(request: Request, call_next: Any) -> Any:
            # Origin guard for the write APIs: a page on another origin must not
            # POST to the household server. The app's own fetches carry the
            # server's origin (or none, for curl); the auth endpoints are
            # exempt (the flow redirects cross-origin). A body over the cap is
            # refused before any route reads it.
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                raw_length = request.headers.get("content-length")
                chunked = "transfer-encoding" in request.headers
                if chunked or (raw_length is not None and not raw_length.isdigit()):
                    # a chunked or unmeasured body wins over Content-Length and
                    # is read with a hard ceiling; a cached body is handed
                    # downstream on the same receive
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > self.REQUEST_BODY_CAP:
                            return JSONResponse({"ok": False, "error": "request body too large"}, status_code=413)
                        chunks.append(chunk)
                    request._body = b"".join(chunks)  # noqa: SLF001 — Starlette's body cache
                elif raw_length is not None and int(raw_length) > self.REQUEST_BODY_CAP:
                    return JSONResponse({"ok": False, "error": "request body too large"}, status_code=413)
            if request.method in ("POST", "PUT", "PATCH", "DELETE") and not request.url.path.startswith("/api/auth/"):
                origin = request.headers.get("origin")
                if origin:
                    host = request.headers.get("host", "")
                    if origin.rstrip("/") not in (f"http://{host}", f"https://{host}"):
                        return JSONResponse({"ok": False, "error": "cross-origin write rejected"}, status_code=403)
            return await call_next(request)

        @app.middleware("http")
        async def gate_data(request: Request, call_next: Any) -> Any:
            # the archive's data is the private layer — a session is required
            # to read it, and the session
            # must be one of the FAMILY's: a Google account that signs in is not
            # family. The app shell stays
            # public so the gate can load, and so does sign-in itself.
            path = request.url.path
            cookie = request.cookies.get(auth.GoogleOAuth.COOKIE_NAME)
            write = request.method in ("POST", "PUT", "PATCH", "DELETE")
            # logout is a write on the auth surface: require the CSRF token
            # when a live session is signing out. The other auth routes are
            # the sign-in flow itself and need no session.
            if (
                path == "/api/auth/logout"
                and write
                and auth.session_from_cookie(cookie) is not None
                and not auth.csrf_matches(cookie, request.headers.get("x-csrf-token"))
            ):
                return JSONResponse({"ok": False, "error": "missing or invalid CSRF token"}, status_code=403)
            # first match is public: the sign-in flow and the health probe. Every
            # other /api path and every /data path is the archive.
            if path.startswith(("/data/", "/api/")) and not path.startswith(("/api/auth/", "/api/health")):
                session_record = auth.session_from_cookie(cookie)
                session = None if session_record is None else session_record.user
                if session is None:
                    # the projection files have no route of their own to answer a
                    # 401 (a static mount serves them), so the guard answers here;
                    # the API routes each answer their own 401 with their own words
                    if path.startswith("/data/"):
                        return JSONResponse({"ok": False, "error": "sign in to read the archive"}, status_code=401)
                else:
                    if live is not None:
                        account = live.accounts.for_email(session.email)
                        allowed = account is not None and account.disabled_at is None
                        reason = "not an invited account" if account is None else "account is disabled"
                    else:
                        allowed = auth.is_family(session)
                        reason = "not on the family list"
                    if not allowed:
                        # two-tier: the phone gets the fact, the log gets the account —
                        # a mistyped allowlist entry is otherwise a 403 with no trace
                        logger.info("gate: refused %s — %s", session.email, reason)
                        return _refusal(403, "this account is not on the archive's family list")
                    if write and not auth.csrf_matches(cookie, request.headers.get("x-csrf-token")):
                        return JSONResponse({"ok": False, "error": "missing or invalid CSRF token"}, status_code=403)
            return await call_next(request)

    def _register_sync_batches_route(self) -> None:
        """The sync agent’s batch list and its drafts."""
        app, session_user, work_dir, registry_dir, live = (
            self.app,
            self.session_user,
            self.work_dir,
            self.registry_dir,
            self.live,
        )

        @app.get("/api/sync/batches")
        def sync_batches(request: Request) -> Any:
            """Every adopted batch, newest first — the review surface's batch
            list (the batch label + status ride the registry record or the live
            batch row), each with the pages waiting in the "Check the rows"
            queue."""
            _require_signed_in(session_user, request, message="sign in to read the batches")
            if live is not None:
                return {"batches": ReviewView(live).batches()}
            if not registry_dir.parent.is_dir():
                # The workspace (the Loft disk) is unmounted: an operator error,
                # not "no review work" — the hub must say so instead of silently
                # showing only the import/identify queues and losing the rows.
                return JSONResponse(
                    {
                        "error": "the review workspace is not available",
                        "detail": "is the Loft disk mounted?",
                    },
                    status_code=503,
                )
            try:
                batches: list[dict[str, Any]] = []
                for batch in list_batches(registry_dir):
                    record = batch.to_dict()
                    readings = BatchReadings(work_dir, str(record["batch_id"]))
                    record["pages_pending"] = pages_pending(readings, list(record.get("pages") or {}))
                    readiness = document_readiness(
                        [list(boundary.get("pages") or []) for boundary in record.get("boundaries") or []], readings
                    )
                    record["documents_ready"] = readiness.fully
                    record["documents_partial"] = readiness.partly
                    batches.append(record)
                return {"batches": batches}
            except RegistryError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)

    def _register_claims_route(self) -> None:
        """The review queue — the open claims and their counts by origin (C1).

        The queue is a view over `claims`: resolving every claim empties it,
        and a reopened item appears as a new claim beside the resolved one."""
        app, session_user = self.app, self.session_user

        @app.get("/api/claims")
        def claims(request: Request) -> Any:
            _require_signed_in(session_user, request, message="sign in to read the review queue")
            if self.live is None:
                return ClaimsAnswer({}, []).to_dict()
            return ClaimsAnswer(
                self.live.claims.counts(),
                [claim.to_dict() for claim in self.live.claims.open_claims()],
            ).to_dict()

    def _register_sync_drafts_route(self) -> None:
        """The sync agent’s drafts."""
        app, session_user, work_dir, registry_dir, live, narrator = (
            self.app,
            self.session_user,
            self.work_dir,
            self.registry_dir,
            self.live,
            self.narrator,
        )

        @app.get("/api/sync/batch/{batch_id}/drafts")
        def sync_drafts(batch_id: str, request: Request) -> Any:
            """The machine drafts the review surface reads (guesses + boundaries
            + layout, docs/TECHSPEC/03-import-and-pipeline.md §16.16), with the registry's per-document
            review status merged in (the registry is the status' home — the
            guess stage's boundaries.json never changes after review).

            With ``doc`` + ``page`` the answer is the one page the row screen
            opened: the document's maps are cut to that page. The row screen
            needs one page, not every document and page in the batch."""
            _require_signed_in(session_user, request, message="sign in to read the drafts")
            mine = narrator(request)
            reviewer = mine.person if mine is not None else None
            try:
                if live is not None:
                    view = ReviewView(live)
                    record_label = view.label(batch_id)
                    documents = view.documents(batch_id, reviewer)
                    processing = view.processing(batch_id)
                else:
                    record = load_batch(batch_id, registry_dir)
                    record_label = record.label
                    documents = _file_draft_documents(
                        record,
                        draft_payloads(batch_id, work_dir),
                        BatchReadings(work_dir, batch_id),
                    )
                    processing = page_job_state(batch_id, work_dir)
                raw_doc = request.query_params.get("doc")
                raw_page = request.query_params.get("page")
                if raw_doc is not None or raw_page is not None:
                    if raw_doc is None or raw_page is None:
                        return JSONResponse({"error": "doc and page must be provided together"}, status_code=400)
                    try:
                        doc_number = int(raw_doc)
                        page_number = int(raw_page)
                    except ValueError:
                        return JSONResponse({"error": "doc and page must be integers"}, status_code=400)
                    if doc_number < 0 or doc_number >= len(documents):
                        return JSONResponse({"error": "no such document"}, status_code=400)
                    chosen = documents[doc_number]
                    document_pages: list[Any] = list(chosen.get("pages") or [])
                    if page_number < 0 or page_number >= len(document_pages):
                        return JSONResponse({"error": "no such page"}, status_code=400)
                    page_name = document_pages[page_number]
                    checked_pages = sorted((chosen.get("adjusted_rows") or {}).keys())
                    for key in (
                        "texts",
                        "layouts",
                        "orientations",
                        "row_adjustments",
                        "adjusted_rows",
                        "tints",
                        "ticks",
                        "links",
                    ):
                        value = chosen.get(key)
                        if isinstance(value, dict):
                            chosen[key] = {page_name: value[page_name]} if page_name in value else {}
                    chosen["checked_pages"] = checked_pages
                    documents = [chosen]
                return BatchDraftsAnswer(
                    batch_id=batch_id,
                    label=record_label,
                    documents=documents,
                    processing=processing,
                ).to_dict()
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except RegistryError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)

    def _begin_page_job(self, batch_id: str, page: str) -> None:
        """Open the page's reprocess job — the live store when bound, the old
        work file otherwise."""
        if self.archive.page_writes is not None:
            self.archive.start_page_job(page_id_of(batch_id, page), "reread", actor="pipeline")
        else:
            set_page_job(batch_id, page, "transcribing", self.work_dir)

    def _mark_page_job(self, batch_id: str, page: str, state: str | None) -> None:
        """Record the reprocess's outcome — the live store when bound, the old
        work file otherwise."""
        if self.archive.page_writes is not None:
            page_id = page_id_of(batch_id, page)
            if state is None:
                self.archive.finish_page_job(page_id, actor="pipeline")
            else:
                self.archive.fail_page_job(page_id, "the re-read failed", actor="pipeline")
        else:
            set_page_job(batch_id, page, state, self.work_dir)

    def _reprocess_page(self, batch_id: str, page: str) -> None:
        """Re-run a page's transcription in a background thread — the async
        half of the rotate and re-read routes (one way through the reprocess
        seam). The reprocess owns the page's job state itself: it clears it on
        success, marks it failed on error."""
        work_dir = self.work_dir
        registry_dir = self.registry_dir
        live = self.live
        read_projection = self.read_projection

        def _job() -> None:
            try:
                people = [
                    str(p["name"]) for p in read_projection(filename="people.json", key="people") if p.get("name")
                ]
                places = [
                    str(p["name"]) for p in read_projection(filename="places.json", key="places") if p.get("name")
                ]
                label = None
                if live is not None:
                    batch_state = live.batches.get(batch_id)
                    label = batch_state.label if batch_state is not None else None
                else:
                    with contextlib.suppress(RegistryError):
                        label = load_batch(batch_id, registry_dir).label
                reprocess_page_transcription(
                    batch_id,
                    page,
                    work_dir,
                    registry_dir=registry_dir,
                    people=people,
                    places=places,
                    label=label,
                    set_job=lambda state: self._mark_page_job(batch_id, page, state),
                )
            # The background thread's terminal handler — logger.exception
            # lucidlint: ignore swallow is the observable surface; the thread ends
            except Exception:
                logger.exception("reprocess failed for %s/%s", batch_id, page)

        threading.Thread(target=_job, daemon=True).start()

    def _register_sync_page_routes(self) -> None:
        """The sync agent’s page reads and its reprocess/rotate/reread actions."""
        app, archive, session_user, work_dir, registry_dir, _reprocess, live = (
            self.app,
            self.archive,
            self.session_user,
            self.work_dir,
            self.registry_dir,
            self.reprocess,
            self.live,
        )

        def _start_processing(batch_id: str, page: str) -> PageProcessingAnswer:
            """Record the job and hand the page to the reprocess seam — the
            rotate and re-read routes' one way through."""
            self._begin_page_job(batch_id, page)
            (_reprocess or self._reprocess_page)(batch_id, page)
            return PageProcessingAnswer(batch_id=batch_id, page=page, processing=True)

        @app.get("/api/sync/batch/{batch_id}/page/{page:path}")
        def sync_page(batch_id: str, page: str, request: Request) -> Any:
            """The oriented page image the review surface renders (auth-gated
            like the drafts; batch id and page name become path segments —
            validated by the sync contract's guard)."""
            _require_signed_in(session_user, request, message="sign in to read the pages")
            if not BATCH_ID.match(batch_id) or not safe_page_name(page):
                return JSONResponse({"error": "invalid batch or page name"}, status_code=400)
            artefacts = BatchArtefacts(work_dir, batch_id)
            source = artefacts.oriented(page)
            if not source.is_file():
                # a photo/drawing page skips orientation entirely (the grouping
                # scorer puts the postcard's picture side into its document —
                # the review surface must still see the image)
                if live is not None:
                    batch_state = live.batches.get(batch_id)
                    if batch_state is None:
                        return JSONResponse({"error": f"no such batch: {batch_id}"}, status_code=404)
                    batch_folder = Path(str(batch_state.path))
                else:
                    try:
                        record = load_batch(batch_id, registry_dir)
                    except RegistryError:
                        return JSONResponse({"error": f"no such batch: {batch_id}"}, status_code=404)
                    batch_folder = record.path
                source = batch_folder / page
                if not source.is_file():
                    return JSONResponse({"error": "no such page"}, status_code=404)
            try:
                image = artefacts.view_image(page, source)
            # a corrupt or unreadable source still has to show; the log names
            # the page and the source itself is the visible fallback
            # lucidlint: ignore swallow the source image is the visible fallback
            except (OSError, ValueError):
                logger.exception("view image failed for %s/%s", batch_id, page)
                image = source
            return FileResponse(image)

        @app.post("/api/sync/batch/{batch_id}/page/{page:path}/rotate")
        def sync_rotate_page(batch_id: str, page: str, request: Request, body: Mapping[str, Any] | None = None) -> Any:
            """The reviewer's orientation fix. The intent is the
            DESIRED cumulative rotation in quarter-turns — no image travels, the
            backend has it (the front and back end are different boxes). The
            fast rotation (image + box remap) applies synchronously; the slow
            re-transcription runs as the async job, the page marked
            "transcribing" in the drafts payload meanwhile — the surface greys
            the document with a note and the reviewer navigates on."""
            _require_signed_in(session_user, request, message="sign in to fix pages")
            # 0 is a real intent: the reviewer's rotate-back to the ORIGINAL
            # orientation (the UI's % 4 range) — rejecting it defaulted to a
            # wrong +90
            quarters = RotatePageRequest.from_dict(body or {}).quarters
            try:
                rotated = rotate_page(batch_id, page, quarters, work_dir, archive=archive)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            if not rotated:
                return PageProcessingAnswer(batch_id=batch_id, page=page, processing=False)
            return _start_processing(batch_id, page)

        @app.post("/api/sync/batch/{batch_id}/page/{page:path}/reread")
        def sync_reread_page(batch_id: str, page: str, request: Request) -> Any:
            """Retry a page's re-read after its last one failed (the reading
            model was unreachable): clear the failed state, mark transcribing,
            and re-run the reprocess over the CURRENT image. Orientation is
            untouched — this only re-runs OCR (PRD VR10 AC14)."""
            _require_signed_in(session_user, request, message="sign in to re-read pages")
            if not BATCH_ID.match(batch_id) or not safe_page_name(page):
                return JSONResponse({"error": "invalid batch or page name"}, status_code=400)
            return _start_processing(batch_id, page)

    def _register_row_adjustment_route(self) -> None:
        """The sync agent’s drawn row corrections."""
        app, archive, narrator, work_dir, registry_dir = (
            self.app,
            self.archive,
            self.narrator,
            self.work_dir,
            self.registry_dir,
        )

        @app.post("/api/sync/batch/{batch_id}/page/{page:path}/row-adjustments")
        def sync_row_adjustments(
            batch_id: str, page: str, request: Request, body: Mapping[str, Any] | None = None
        ) -> Any:
            """The reviewer's drawn row lines -> the page's corrected rows.

            The lines are the drawn indications (normalised polylines); the
            build (`tools/rows.py` rows.adjust) groups the page's PERSISTED
            words and the correction is written beside the reading (the lines
            and the rows they made), so a reopened page shows what the reviewer
            drew and what it produced. A page without persisted words (read
            before the read stage wrote them) is refused with the remedy —
            never a silent empty build."""
            mine = _require_signed_in(narrator, request, message="sign in to correct rows")
            if not BATCH_ID.match(batch_id) or not safe_page_name(page):
                return JSONResponse({"error": "invalid batch or page name"}, status_code=400)
            try:
                adjustments = RowAdjustments.from_dict(dict(body) if body else {})
                correction = apply_row_adjustments(
                    batch_id,
                    page,
                    adjustments,
                    work_dir,
                    registry_dir=registry_dir,
                    archive=archive,
                    actor=mine.person or "review",
                )
            except LiveError as exc:
                # the page is not in the live store (a batch adopted after the
                # import): the correction has nowhere to write yet
                return JSONResponse({"error": str(exc)}, status_code=409)
            except (RegistryError, ValueError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)  # client errors are 4xx, never 500
            return RowAdjustmentsAnswer(
                batch_id=batch_id,
                page=page,
                rows=Rows.to_dict(correction.rows)["rows"],
                violations=correction.violations,
                tints=correction.tints,
            ).to_dict()

    def _register_page_review_state_routes(self) -> None:
        """The reviewer's ticks and insertion links, written through the page
        service — one change per request, one request per change."""
        app, archive, narrator = self.app, self.archive, self.narrator

        def _reviewer(request: Request, batch_id: str, page: str, message: str) -> ReviewTarget | JSONResponse:
            mine = _require_signed_in(narrator, request, message=message)
            if not BATCH_ID.match(batch_id) or not safe_page_name(page):
                return JSONResponse({"error": "invalid batch or page name"}, status_code=400)
            if not mine.person:
                return JSONResponse({"error": "the signed-in account is not a person in the archive"}, status_code=409)
            return ReviewTarget(page_id=page_id_of(batch_id, page), reviewer=mine.person)

        @app.post("/api/sync/batch/{batch_id}/page/{page:path}/ticks")
        def sync_page_ticks(batch_id: str, page: str, request: Request, body: Mapping[str, Any] | None = None) -> Any:
            """The reviewer's ticks on one page — one change, replacing only
            this reviewer's ticks; another reviewer's stay."""
            target = _reviewer(request, batch_id, page, "sign in to check rows")
            if isinstance(target, JSONResponse):
                return target
            try:
                parsed = TicksRequest.from_dict(body or {})
                archive.set_page_checks(
                    target.page_id,
                    parsed.ticks,
                    reviewer_person_id=target.reviewer,
                    actor=target.reviewer,
                )
            except (ArchiveError, LiveError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=409)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            return PageReviewStateAnswer(batch_id=batch_id, page=page).to_dict()

        @app.post("/api/sync/batch/{batch_id}/page/{page:path}/links")
        def sync_page_links(batch_id: str, page: str, request: Request, body: Mapping[str, Any] | None = None) -> Any:
            """The page's insertion links — one change for the placement."""
            target = _reviewer(request, batch_id, page, "sign in to place phrases")
            if isinstance(target, JSONResponse):
                return target
            try:
                parsed = LinksRequest.from_dict(body or {})
                archive.set_page_links(
                    target.page_id,
                    tuple(link.to_row(target.page_id) for link in parsed.links),
                    actor=target.reviewer,
                )
            except (ArchiveError, LiveError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=409)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            return PageReviewStateAnswer(batch_id=batch_id, page=page).to_dict()

    def _register_sync_decision_routes(self) -> None:
        """The sync agent’s approvals and confirmations."""
        app, archive, narrator, session_user, work_dir, registry_dir = (
            self.app,
            self.archive,
            self.narrator,
            self.session_user,
            self.work_dir,
            self.registry_dir,
        )

        @app.post("/api/sync/approvals")
        def sync_approvals(payload: Mapping[str, Any], request: Request) -> Any:
            """The per-page approval: one page's text is agreed on its own; the
            document's item is minted as a draft from the approved pages and is
            catalogued when every text page is approved."""
            _require_signed_in(session_user, request, message="sign in to approve pages")
            try:
                batch_id = str(payload["batch_id"])
                page = str(payload["page"])
                text = str(payload["text"])
                approval = approve_page(
                    batch_id,
                    page,
                    text,
                    context=ApprovalContext(archive, work_dir, registry_dir),
                    # one record, one wire shape (the nested `facts` object;
                    # a flat title/date/date_precision from an older outbox
                    # still parses)
                    facts=replace(
                        DocumentFacts.from_wire(payload),
                        by=str(getattr(session_user(request), "email", "") or ""),
                    ),
                )
            except (KeyError, TypeError, ValueError, RegistryError, ArchiveError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            self.publish()
            return ApprovalsAnswer(
                batch_id=batch_id,
                page=approval.page,
                item_id=approval.item_id,
                document_complete=approval.document_complete,
                pages_approved=approval.pages_approved,
                pages_total=approval.pages_total,
            )

        @app.post("/api/sync/confirmations")
        def sync_confirmations(payload: Mapping[str, Any], request: Request) -> Any:
            """The backend receiver: validate, record (the agreed document becomes
            its archive item; the registry records the review), re-publish the
            projection. The frontend never writes the archive."""
            mine = _require_signed_in(narrator, request, message="sign in to send confirmations")
            try:
                confirmation = ConfirmationRequest.from_dict(payload)
                item_id = record_confirmation(
                    confirmation.batch_id,
                    confirmation.doc_index,
                    confirmation.boundary,
                    confirmation.text,
                    archive=archive,
                    title=confirmation.facts.title,
                    date=confirmation.facts.date,
                    date_precision=confirmation.facts.date_precision,
                    registry_dir=registry_dir,
                    actor=mine.person or "review",
                )
            except (TypeError, ValueError, RegistryError, ArchiveError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)  # client errors are 4xx, never 500
            self.publish()
            return ConfirmationAnswer(batch_id=confirmation.batch_id, doc_index=confirmation.doc_index, item_id=item_id)

    def _register_identify_routes(self) -> None:
        """The identification surface: one item, then the decision."""
        app, archive, client, session_user = (
            self.app,
            self.archive,
            self.client,
            self.session_user,
        )

        def _identification_records(item: Item) -> DocumentRecords:
            """The records the document's refs name — the surface renders their
            names and the proposal's evidence beside each ref."""
            people_table = archive.get_identity("people")
            places_table = archive.get_identity("places")
            people: list[Person] = []
            places: list[Place] = []
            for ref in item.people_refs:
                person = people_table.record(ref.id) if people_table is not None else None
                if person is not None:
                    people.append(person)
            for ref in item.place_refs:
                place = places_table.record(ref.id) if places_table is not None else None
                if place is not None:
                    places.append(place)
            return DocumentRecords(tuple(people), tuple(places))

        def _identification_knowledge() -> Knowledge:
            """The pass resolves names against the ARCHIVE's tables, not the
            published projection: the projection is a cache, and a stale one
            would let the pass mint a second id for a record the archive holds."""
            people = archive.get_identity("people")
            places = archive.get_identity("places")
            return Knowledge(people=people.people if people else (), places=places.places if places else ())

        @app.post("/api/identify/document/{item_id}")
        def identify_item(item_id: str, request: Request) -> Any:
            """The stage-7 pass for one agreed document (once), then its stage-8
            state: the item's refs, the records they name, and the count still
            waiting. A document already read is never re-read — the whole point
            of the pass is that the review sees one reading, not a fresh draw
            each visit."""
            _require_signed_in(session_user, request, message="sign in to identify the documents")
            item = archive.get_item(item_id)
            if item is None or item.type != "document":
                return _refusal(404, f"no document {item_id}")
            if not item.identified:
                if client is None:
                    return _refusal(503, "the identification needs the AI — no model client is configured")
                try:
                    identify_document(
                        item_id,
                        archive=archive,
                        client=client,
                        knowledge=_identification_knowledge(),
                    )
                except IdentificationError as exc:
                    return _refusal(502, str(exc))
                except ArchiveError as exc:
                    return _refusal(400, str(exc))
                self.publish()
                item = archive.get_item(item_id) or item
            document_records = _identification_records(item)
            people, places = document_records.people, document_records.places
            claims = document_claims(item=item, records=document_records, text=agreed_text(archive, item))
            return IdentifyAnswer(
                item=item,
                people=people,
                places=places,
                claims=claims.claims,
                pending=item.pending_refs(),
            ).to_dict()

    def _register_identify_decide_route(self) -> None:
        """The identification decision."""
        app, archive, narrator = (
            self.app,
            self.archive,
            self.narrator,
        )

        @app.post("/api/identify/decide")
        def identify_decide(body: Mapping[str, Any], request: Request) -> Any:
            """One stage-8 determination: the mention on the document and the
            record in the identity table move together (the archive's seam), and
            the answer carries what remains."""
            mine = _require_signed_in(narrator, request, message="sign in to identify the documents")
            try:
                fields = IdentifyDecideRequest.from_dict(body)
            except (TypeError, ValueError) as exc:
                return _refusal(400, str(exc))
            pre: Person | Place | None = None
            if fields.kind == "person":
                people_table = archive.get_identity("people")
                pre = people_table.record(fields.entity_id) if people_table is not None else None
            else:
                places_table = archive.get_identity("places")
                pre = places_table.record(fields.entity_id) if places_table is not None else None
            name = pre.name if pre is not None else fields.entity_id
            basis = DecisionBasis.from_dict(fields.basis) if fields.basis else None
            try:
                record = archive.decide_identification(
                    fields.item_id,
                    fields.kind,
                    fields.entity_id,
                    fields.decision,
                    basis.to_dict() if basis else None,
                    actor=mine.person or "review",
                )
            except (KeyError, ValueError, ArchiveError) as exc:
                return _refusal(400, str(exc))
            if record is None:
                return _refusal(404, f"no {fields.kind} {fields.entity_id}")
            self.publish()
            item = archive.get_item(fields.item_id)
            pending = item.pending_refs() if item is not None else 0
            return IdentifyDecideAnswer(
                kind=fields.kind,
                entity=record.to_dict(),
                message=receipt(
                    name,
                    fields.decision,
                    basis,
                    confirmed=pre is not None and pre.status == "confirmed",
                ),
                pending=pending,
            ).to_dict()

    def _register_command_service_routes(self) -> None:
        """The sync agent's local command-apply and cursor routes (service token gated)."""
        app, live = self.app, self.live

        @app.post("/internal/commands/apply")
        def apply_command(body: Mapping[str, Any]) -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            try:
                request = CommandRequest.from_dict(body)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            outcome = live.apply_command(request)
            return outcome.to_dict()

        @app.get("/internal/sync/cursor")
        def sync_cursor() -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            return {"applied_through": live.applied_through()}

        @app.post("/internal/sync/cursor")
        def advance_sync_cursor(body: Mapping[str, Any]) -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            seq = body.get("applied_through")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                return JSONResponse({"error": "applied_through must be a non-negative integer"}, status_code=400)
            return {"applied_through": live.advance_applied_through(seq)}

        @app.post("/internal/messages/apply")
        def mirror_message(body: Mapping[str, Any]) -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            try:
                message = MirroredMessage.from_dict(body)
                session = ReviewWrites(live).mirror_message(message)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except Conflict as exc:
                return JSONResponse({"error": str(exc)}, status_code=409)
            return MirrorMessageAnswer(session_id=session.id, ordinal=message.ordinal).to_dict()

        @app.get("/internal/messages/cursor")
        def messages_cursor() -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            return {"messages_through": live.messages_through()}

        @app.post("/internal/messages/cursor")
        def advance_messages_cursor(body: Mapping[str, Any]) -> Any:
            if live is None:
                return JSONResponse({"error": "no live store is bound"}, status_code=503)
            seq = body.get("messages_through")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                return JSONResponse({"error": "messages_through must be a non-negative integer"}, status_code=400)
            return {"messages_through": live.advance_messages_through(seq)}

    def _register_pending_routes(self) -> None:
        """The sync pending merge, its received marker, and the projection files (the catch-all, last)."""
        app, data_dir, outbox, session_user = (
            self.app,
            self.data_dir,
            self.outbox,
            self.session_user,
        )

        @app.get("/api/sync/pending")
        def sync_pending(request: Request) -> Any:
            """The catch-up: the backend pulls anything the real-time push missed."""
            _require_signed_in(session_user, request, message="sign in to pull the outbox")
            return {"pending": [{"id": item_id, **payload} for item_id, payload in outbox.pending()]}

        @app.post("/api/sync/pending/received")
        def sync_received(body: Mapping[str, Any], request: Request) -> Any:
            """The website marks pulled items received — the outbox drains."""
            _require_signed_in(session_user, request, message="sign in to drain the outbox")
            try:
                outbox.mark_received(ReceivedRequest.from_dict(body).ids)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            return {"ok": True}

        @app.get("/data/{rest:path}")
        def projection_file(rest: str, request: Request) -> Any:
            """The projection the app reads — served from the server's OWN data
            directory, so `--data` means what it says (the app shell's static
            mount would otherwise serve `app/data` whatever the flag held)."""
            if session_user(request) is None:
                return JSONResponse({"ok": False, "error": "sign in to read the archive"}, status_code=401)
            root = data_dir.resolve()
            path = (root / rest).resolve()
            if root not in path.parents or not path.is_file():
                return JSONResponse({"ok": False, "error": "no such data file"}, status_code=404)
            return FileResponse(path)


def _bind_live_services(
    archive: Archive, live: BatchStore, work_dir: Path, registry_dir: Path, *, read_db: bool
) -> None:
    """Bind the live write services and their compatibility exporters.

    With the read flag on, the old-shape archive tree is frozen: the services
    still write rows, but no exporter rewrites that tree (the rollback's
    snapshot). The work tree's exporters stay bound — the pipeline reads it
    until B8."""
    archive.bind_identity_service(
        live.identities, (lambda: None) if read_db else CompatibilityExport(live, archive).write
    )
    item_export = ItemCompatibility(live, archive)
    archive.bind_item_service(ItemWrites(live), (lambda _item_id: None) if read_db else item_export.write)
    review_export = ImportsCompatibility(live, archive)
    archive.bind_review_service(ReviewWrites(live), (lambda: None) if read_db else review_export.write)
    # each flip's opening import, then any record a crash left unexported
    sync_items(ImportSources(live, archive))
    if not read_db:
        item_export.write_all()
    sync_reviews(live, archive)
    if not read_db:
        review_export.write()
    page_export = PageCompatibility(live, work_dir)
    archive.bind_page_service(PageWrites(live), page_export.write, page_export.write_rotation, page_export.write_jobs)
    document_export = BoundariesCompatibility(live, work_dir, registry_dir)
    archive.bind_document_service(DocumentWrites(live), document_export.write_record)
    # a previous process's reprocess threads died with it: a live running
    # job is stale, so it demotes to failed and the batch's file follows
    archive.demote_page_jobs(actor="pipeline")


def build_app(
    config: ServerConfig,
    _env: Mapping[str, str] | None = None,
    _reprocess: Callable[[str, str], None] | None = None,
) -> FastAPI:
    """The FastAPI app with the store/client/dirs bound (DI for tests).
    ``_env`` overrides the process environment for the build-time checks
    (the session secret); None reads os.environ."""
    if not auth.session_secret(_env):
        # an empty signing key means forgeable sessions — and the sync write
        # seam rides the session: refuse to start
        raise RuntimeError("THE_LOFT_SESSION_SECRET is not set — refusing to start with forgeable sessions")
    archive = Archive(config.store)
    live = config.live
    data_dir = Path(config.data_dir)
    app_dir = Path(config.app_dir)
    work_dir = Path(config.work_dir) if config.work_dir else LoftPaths.WORK_DIR
    registry_dir = Path(config.registry_dir) if config.registry_dir else LoftPaths.REGISTRY_DIR
    outbox = config.outbox if config.outbox is not None else Outbox(LoftPaths.WORK_DIR.parent / "sync-outbox")

    # B7's read flag: the old-shape archive tree freezes when the reads come
    # from the database; the work tree's exporters stay bound until B8.
    read_db = read_database_enabled(_env)
    if live is not None:
        _bind_live_services(archive, live, work_dir, registry_dir, read_db=read_db)
    client = config.client
    app = FastAPI(title="The Loft", docs_url=None, redoc_url=None)

    @app.exception_handler(_UnauthorizedError)
    async def _unauthorized(request: Request, exc: _UnauthorizedError) -> JSONResponse:
        """The auth boundary's one 401 shape — every route raises the same."""
        return _refusal(401, exc.message)

    app.add_middleware(TextGZipMiddleware, minimum_size=1024)

    routes = _Routes(
        app=app,
        archive=archive,
        live=live,
        client=client,
        data_dir=data_dir,
        work_dir=work_dir,
        registry_dir=registry_dir,
        outbox=outbox,
        reprocess=_reprocess,
        read_db=read_db,
        service_token=ServiceToken.from_env(_env),
    )
    if live is None:
        if not family_members():
            logger.warning(
                "family: THE_LOFT_FAMILY_MEMBERS is empty — nobody can read the archive "
                "until it names the family's Google accounts"
            )
        else:
            malformed = malformed_members()
            if malformed:
                logger.warning(
                    "family: %d entr%s in THE_LOFT_FAMILY_MEMBERS cannot be an email address (%s) — "
                    "those accounts are refused until the list is corrected",
                    len(malformed),
                    "y" if len(malformed) == 1 else "ies",
                    ", ".join(malformed),
                )
    # the surface's registration order is the order the routes are added
    for register in (
        routes._register_public_routes,
        routes._register_auth_routes,
        routes._register_capture_routes,
        routes._register_review_routes,
        routes._register_review_decide_route,
        routes._register_review_text_route,
        routes._register_middleware,
        routes._register_sync_batches_route,
        routes._register_claims_route,
        routes._register_sync_drafts_route,
        routes._register_sync_page_routes,
        routes._register_row_adjustment_route,
        routes._register_page_review_state_routes,
        routes._register_sync_decision_routes,
        routes._register_identify_routes,
        routes._register_identify_decide_route,
        routes._register_command_service_routes,
        routes._register_pending_routes,
    ):
        register()
    app.mount("/", StaticFiles(directory=str(app_dir), html=True), name="app")
    return app


def _hostname_i_addresses() -> list[str]:
    """`hostname -I` output split on whitespace, or [] when it fails."""
    try:
        return subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return []


def lan_addresses() -> list[str]:
    """Every non-loopback address this machine answers on.
    gethostbyname_ex misses hosts whose name doesn't resolve to the LAN
    interface — fall back to `hostname -I` when the hostname does not
    resolve to the LAN interface."""
    try:
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return [a for a in _hostname_i_addresses() if not a.startswith("127.")]
    if not any(not a.startswith("127.") for a in addresses):
        addresses = _hostname_i_addresses()
    return [a for a in addresses if not a.startswith("127.")]


def create_server(
    config: ServerConfig,
    host: str = "127.0.0.1",
    port: int = 8124,
    _reprocess: Callable[[str, str], None] | None = None,
) -> Any:
    """Build the uvicorn server with the given config (DI for tests).
    ``Server`` is the running noun; tests drive this one. ``_reprocess`` is
    the injectable reprocess seam (tests stub it to avoid the real model)."""
    app = build_app(config, _reprocess=_reprocess)
    return uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))


class Server:
    """The archive's serving noun — one server, one serve().

    ``Server(...).serve()`` serves the app (no-cache) and the memory-capture
    API — FastAPI under uvicorn (houses parity: the framework owns query
    decoding, cookie parsing, and redirects). ``create_server``
    stays the DI factory the tests drive.
    """

    # the first-chunk transcription read — enough to spot a mention, never the
    # whole file
    TRANSCRIPTION_PREFIX_BYTES = 4096

    def __init__(
        self,
        config: ServerConfig,
        host: str = "127.0.0.1",
        port: int = 8124,
    ) -> None:
        self.config: ServerConfig = config
        self.host: str = host
        self.port: int = port

    def lan_urls(self) -> list[str]:
        """Every non-loopback address this machine answers on, as http
        URLs on this server's port."""
        return [f"http://{addr}:{self.port}" for addr in lan_addresses()]

    def serve(self) -> None:
        """Run until interrupted — the surface the `loft serve` command starts."""
        # a `.jobs.json` written before states carried their moment is
        # rewritten once, here — the record shape is the only shape a reader
        # meets, so the old one is converted, never tolerated
        migrate_job_states(LoftPaths.WORK_DIR)
        # a previous run's reprocess threads died with the process — any page
        # left "transcribing" demotes to "failed" (its text is stale; the
        # warning shows, never a silent half-done page). The live store's
        # demotion runs in build_app, after the services are bound.
        if self.config.live is None:
            demote_stale_jobs(LoftPaths.WORK_DIR)
        app = build_app(self.config)
        if self.host == "0.0.0.0":
            for url in self.lan_urls():
                print(f"Serving {self.config.app_dir} at {url} (no-cache)")
        else:
            print(f"Serving {self.config.app_dir} on {self.host}:{self.port} (no-cache)")
        uvicorn.run(app, host=self.host, port=self.port, log_level="info")
