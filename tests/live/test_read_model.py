"""D2 — the read model: Snapshot from the DB, the dated R2 release, manifest last."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import override

import pytest
from PIL import Image

from loft.archive.export.media_source import MediaSource
from loft.archive.export.r2_config import R2Config
from loft.archive.export.r2_store import R2Store
from loft.archive.export.r2_store_error import R2StoreError
from loft.archive.export.release_publisher import ReleasePublisher
from loft.archive.export.remote_release import verify_remote_release
from loft.archive.export.s3_response import S3Response
from loft.archive.export.snapshot import Snapshot
from loft.archive.export.view_images import ViewImages
from loft.live.batch_row import BatchState, ScanState
from loft.live.claim_row import ClaimOpening
from loft.live.document_row import DocumentState
from loft.live.items import ContentInput
from loft.live.lock_probe import lock_held
from loft.live.page_row import PageState, RowCheck, RowLink
from loft.live.store import LiveStore
from loft.records.records import Item, Person, Place, Theme
from loft.records.rows_reading import RowsReading

BATCH = "b1"
PAGE_ID = f"{BATCH}/p1.jpg"
DOC_ID = f"{BATCH}/doc-1"
NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
AT = "2026-12-15T11:00:00+00:00"


def _reading() -> RowsReading:
    return RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": 600,
            "height": 1600,
            "rotation": 0,
            "revision": 1,
            "lines": [
                {
                    "index": 0,
                    "text": "one two",
                    "box": [50, 400, 550, 500],
                    "words": [
                        {"x0": 60, "y0": 420, "x1": 160, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
                        {"x0": 200, "y0": 420, "x1": 300, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
                    ],
                }
            ],
            "words": [
                {"x0": 60, "y0": 420, "x1": 160, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
                {"x0": 200, "y0": 420, "x1": 300, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
            ],
        }
    )


def _item() -> tuple[Item, tuple[ContentInput, ...], dict[str, bytes]]:
    story = "We went to Mallowfield.\n"
    item = Item.from_dict(
        {
            "id": "letter-aria",
            "type": "letter",
            "title": "The trip to Mallowfield",
            "date": "1960",
            "date_precision": "year",
            "status": "catalogued",
            "people": [{"id": "p-aria", "status": "confirmed"}],
            "places": [{"id": "pl-mallowfield", "status": "confirmed"}],
            "themes": [{"id": "t-letters", "status": "confirmed"}],
            "assets": [{"kind": "transcription", "file": "transcription.txt", "caption": "The transcription"}],
        }
    )
    return (
        item,
        (ContentInput(kind="transcription", data=story.encode("utf-8"), trust="confirmed"),),
        {"transcription.txt": story.encode("utf-8")},
    )


def _seed(store: LiveStore) -> str:
    with store.change(actor="import") as change:
        change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow"}))
        change.places.save(Place.from_dict({"id": "pl-mallowfield", "name": "Mallowfield"}))
        change.themes.save(Theme.from_dict({"id": "t-letters", "title": "The letters home", "items": []}))
        item, content, files = _item()
        change.items.save(item, content=content, files=files)
    with store.change(actor="import") as change:
        batch = BatchState(
            batch_id=BATCH,
            label="A pile",
            source="external",
            path="/scans/pile",
            status="review",
            arrived_at="2026-12-15T10:00:00+00:00",
            started_at="",
            started_pid=0,
            started_host="",
            fingerprint=["page-sha"],
            content_changed=False,
        )
        change.batches.save(batch, (ScanState.of(batch, "p1.jpg", "page-sha", 0),))
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="page-sha",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=_reading(),
        )
        change.documents.save(
            DocumentState(
                document_id=DOC_ID,
                item_id=None,
                batch_id=BATCH,
                doc_index=1,
                title="A letter",
                date_json=None,
                date=None,
                date2=None,
                date_precision=None,
                status="review",
                greeting=None,
                signoff=None,
                text_sha=None,
                confirmed_at=None,
            ),
            (PAGE_ID,),
        )
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (RowCheck(PAGE_ID, 1, "p-aria", "checked", AT),))
        change.pages.set_links(PAGE_ID, (RowLink(PAGE_ID, 1, 1, 4, "confirmed"),))
        claim = change.claims.open_claim(
            ClaimOpening("document", DOC_ID, "document", DOC_ID, "disposition", f"{DOC_ID}: {PAGE_ID}")
        )
    return claim.claim_id


class _MemoryObjects:
    """In-memory ObjectStore with a write log."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.writes: list[str] = []
        self.fail_on: str | None = None

    def put(self, key: str, body: bytes, *, content_type: str) -> None:
        if self.fail_on and key.endswith(self.fail_on):
            self.fail_on = None
            raise RuntimeError(f"simulated upload failure at {key}")
        self.writes.append(key)
        self.objects[key] = (body, content_type)

    def get(self, key: str) -> bytes | None:
        entry = self.objects.get(key)
        return None if entry is None else entry[0]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def list(self, prefix: str) -> tuple[str, ...]:
        return tuple(sorted(key for key in self.objects if key.startswith(prefix)))


def test_snapshot_builds_the_browse_and_review_halves_from_the_database() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        claim_id = _seed(store)
        snapshot = Snapshot.capture(store, now=NOW)
        files = {file.path: file.body for file in snapshot.files}
        assert set(files) >= {
            "index.json",
            "people.json",
            "places.json",
            "orgs.json",
            "themes.json",
            "imports.json",
            "transcripts.json",
            "search.json",
            "continuity.json",
            "batches.json",
            "review/index.json",
            f"review/{DOC_ID}.json",
        }
        assert snapshot.seq > 0 and snapshot.published_at == NOW.isoformat()
        index = json.loads(files["index.json"])
        assert index["generated"] == "2026-12-15"
        assert [item["id"] for item in index["items"]] == ["letter-aria"]
        assert json.loads(files["transcripts.json"]) == {"letter-aria": "We went to Mallowfield.\n"}
        assert "letter-aria" in files["search.json"].decode("utf-8")
        assert json.loads(files["continuity.json"])["threshold_nights"] == 1

        review_index = json.loads(files["review/index.json"])
        assert [claim["claim_id"] for claim in review_index["claims"]] == [claim_id]
        assert review_index["documents"][0]["document_id"] == DOC_ID
        assert review_index["batches"][0]["batch_id"] == BATCH
        batches = json.loads(files["batches.json"])["batches"]
        assert batches[0]["batch_id"] == BATCH
        assert batches[0]["documents"][0]["document_id"] == DOC_ID
        assert batches[0]["documents"][0]["pages"] == ["p1.jpg"]
        assert batches[0]["pages"]["p1.jpg"]["document_id"] == DOC_ID
        assert batches[0]["pages"]["p1.jpg"]["page"]["page_id"] == PAGE_ID
        review = json.loads(files[f"review/{DOC_ID}.json"])
        assert review["document"]["document_id"] == DOC_ID
        page = review["pages"][0]
        assert page["page"]["page_id"] == PAGE_ID
        assert page["reading"]["lines"][0]["text"] == "one two"
        assert page["rows"][0]["ordinal"] == 1 and page["rows"][0]["box"] == [50, 400, 550, 500]
        assert page["checks"][0]["state"] == "checked"
        assert page["links"][0]["target_row"] == 1
        assert any(len(sha) == 64 for sha in snapshot.content)

        with store.change(actor="p-aria") as change:
            change.claims.resolve(claim_id)
        after = {file.path: file.body for file in Snapshot.capture(store, now=NOW).files}
        assert json.loads(after["review/index.json"])["claims"] == []
        assert json.loads(after["review/index.json"])["documents"] == []
        # The document is still a review draft before the row check, so its
        # payload stays published for the batch view; resolving the claim
        # only empties the queue index, not the document itself.
        assert f"review/{DOC_ID}.json" in after
    finally:
        store.close()


def test_snapshot_reads_a_versioned_content_file_through_its_asset_kind() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        with store.change(actor="import") as change:
            change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow"}))
            change.places.save(Place.from_dict({"id": "pl-mallowfield", "name": "Mallowfield"}))
            change.themes.save(Theme.from_dict({"id": "t-letters", "title": "The letters home", "items": []}))
            change.items.save(
                Item.from_dict(
                    {
                        "id": "letter-versioned",
                        "type": "letter",
                        "title": "A versioned letter",
                        "date": "1960",
                        "date_precision": "year",
                        "status": "catalogued",
                        "people": [],
                        "places": [],
                        "themes": [],
                        "assets": [
                            {"kind": "transcription", "file": "transcription-11.txt", "caption": "The transcription"}
                        ],
                    }
                ),
                content=(ContentInput(kind="transcription", data=b"A versioned transcription.\n", trust="confirmed"),),
                files={"transcription-11.txt": b"A versioned transcription.\n"},
            )
        files = {file.path: file.body for file in Snapshot.capture(store, now=NOW).files}
        assert json.loads(files["transcripts.json"]) == {"letter-versioned": "A versioned transcription.\n"}
    finally:
        store.close()


def test_publish_uploads_files_then_manifest_and_trims_the_old_release() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        _seed(store)
        objects = _MemoryObjects()
        times = iter([NOW, datetime(2026, 12, 15, 12, 5, 0, tzinfo=UTC)])
        publisher = ReleasePublisher(objects, clock=lambda: next(times))
        first = publisher.publish(store)
        assert objects.writes[-1] == f"releases/{first.release}/manifest.json"
        manifest = json.loads(objects.get(f"releases/{first.release}/manifest.json") or b"{}")
        assert manifest["schema"] == 1 and manifest["seq"] > 0
        assert manifest["published_at"] == NOW.isoformat()
        for path, digest in manifest["files"].items():
            body = objects.get(f"releases/{first.release}/{path}")
            assert body is not None and len(body) == digest["size"]
        assert manifest["content"]
        assert first.deleted == 0

        second = publisher.publish(store)
        assert second.release != first.release
        assert not any(key.startswith(f"releases/{first.release}/") for key in objects.objects)
        assert objects.get(f"releases/{second.release}/manifest.json") is not None
        assert second.deleted > 0
    finally:
        store.close()


def test_publish_renders_view_images_and_reuses_them_across_releases(tmp_path: Path) -> None:
    scans = tmp_path / "scans"
    scans.mkdir()
    Image.new("RGB", (40, 60), (200, 180, 150)).save(scans / "p1.jpg", "JPEG")
    archive = tmp_path / "archive"
    asset_path = archive / "assets" / "letter-aria" / "page-1.jpg"
    asset_path.parent.mkdir(parents=True)
    Image.new("RGB", (60, 40), (40, 80, 120)).save(asset_path, "JPEG")
    store = LiveStore.in_memory(app_version="test")
    try:
        with store.change(actor="import") as change:
            change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow"}))
            change.places.save(Place.from_dict({"id": "pl-mallowfield", "name": "Mallowfield"}))
            change.themes.save(Theme.from_dict({"id": "t-letters", "title": "The letters home", "items": []}))
            batch = BatchState(
                batch_id=BATCH,
                label="A pile",
                source="external",
                path=str(scans),
                status="review",
                arrived_at="2026-12-15T10:00:00+00:00",
                started_at="",
                started_pid=0,
                started_host="",
                fingerprint=["scan-sha"],
                content_changed=False,
            )
            change.batches.save(batch, (ScanState.of(batch, "p1.jpg", "scan-sha", 0),))
            change.pages.save(
                PageState(
                    page_id=PAGE_ID,
                    image_asset_id=PAGE_ID,
                    sha256="scan-sha",
                    revision=1,
                    rotation=0,
                    category="writing",
                    status="new",
                )
            )
            change.items.save(
                Item.from_dict(
                    {
                        "id": "letter-aria",
                        "type": "letter",
                        "title": "The trip to Mallowfield",
                        "date": "1960",
                        "date_precision": "year",
                        "status": "catalogued",
                        "people": [],
                        "places": [],
                        "themes": [],
                        "assets": [{"kind": "page", "file": "page-1.jpg", "caption": "Page 1"}],
                    }
                ),
                files={"page-1.jpg": asset_path.read_bytes()},
            )
        objects = _MemoryObjects()
        publisher = ReleasePublisher(
            objects,
            clock=lambda: NOW,
            view_images=ViewImages(tmp_path / "work", archive, allowed_roots=(scans,)),
        )
        first = publisher.publish(store, release="20261215T130000000000Z")
        assert first.media_uploaded == 2 and first.media_reused == 0 and first.media_bytes > 0
        prefix = "releases/20261215T130000000000Z/"
        media = json.loads(objects.get(prefix + "media.json") or b"{}")
        page_sha = media["pages"][PAGE_ID]["sha256"]
        asset_sha = media["assets"]["letter-aria/page-1.jpg"]["sha256"]
        page_body = objects.get(f"media/{page_sha}")
        asset_body = objects.get(f"media/{asset_sha}")
        assert page_body is not None and page_body[:4] == b"RIFF"
        assert asset_body is not None and asset_body[:4] == b"RIFF"
        assert objects.objects[f"media/{page_sha}"][1] == "image/webp"
        manifest = json.loads(objects.get(prefix + "manifest.json") or b"{}")
        assert "media.json" in manifest["files"]
        assert page_sha in manifest["content"] and asset_sha in manifest["content"]

        second = publisher.publish(store, release="20261215T130100000000Z")
        assert second.media_uploaded == 0 and second.media_reused == 2
        assert second.deleted > 0
        assert objects.get(f"media/{page_sha}") is not None
    finally:
        store.close()


def test_view_images_reject_sources_outside_the_allowed_roots(tmp_path: Path) -> None:
    outside = tmp_path / "outside.jpg"
    Image.new("RGB", (10, 10), (0, 0, 0)).save(outside, "JPEG")
    archive = tmp_path / "archive"
    archive.mkdir()
    images = ViewImages(tmp_path / "work", archive)
    with pytest.raises(ValueError, match="outside the allowed roots"):
        images.render((MediaSource("page", "b1/p1.jpg", str(outside), "image/jpeg"),))
    with pytest.raises(ValueError, match="escapes"):
        images.render((MediaSource("asset", "item/page.jpg", "../outside.jpg", "image/jpeg"),))


def test_a_partial_upload_has_no_manifest_and_a_retry_reuses_the_objects() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        _seed(store)
        objects = _MemoryObjects()

        def clock() -> datetime:
            return NOW

        publisher = ReleasePublisher(objects, clock=clock)
        old = publisher.publish(store, release="20261215T110000000000Z")
        assert old.uploaded > 0

        partial = "20261215T120000000000Z"
        objects.fail_on = "manifest.json"
        with pytest.raises(RuntimeError, match="simulated upload failure"):
            publisher.publish(store, release=partial)
        assert objects.get(f"releases/{partial}/manifest.json") is None
        assert objects.get(f"releases/{old.release}/manifest.json") is not None
        uploaded_data = [key for key in objects.objects if key.startswith(f"releases/{partial}/")]
        assert uploaded_data and all(not key.endswith("manifest.json") for key in uploaded_data)

        objects.writes.clear()
        retried = publisher.publish(store, release=partial)
        assert objects.writes == [f"releases/{partial}/manifest.json"]
        assert retried.uploaded == 1 and retried.reused == len(uploaded_data)
        assert objects.get(f"releases/{partial}/manifest.json") is not None
        assert not any(key.startswith(f"releases/{old.release}/") for key in objects.objects)
        assert retried.deleted == len(uploaded_data) + 1
    finally:
        store.close()


def test_rollback_is_a_republish_that_produces_the_same_release_files() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        _seed(store)
        objects = _MemoryObjects()
        times = iter(
            [
                NOW,
                datetime(2026, 12, 15, 12, 1, 0, tzinfo=UTC),
                datetime(2026, 12, 15, 12, 2, 0, tzinfo=UTC),
            ]
        )
        publisher = ReleasePublisher(objects, clock=lambda: next(times))
        original = publisher.publish(store)
        original_manifest = json.loads(objects.get(f"releases/{original.release}/manifest.json") or b"{}")
        original_index = objects.get(f"releases/{original.release}/index.json")
        _ = publisher.publish(store)
        rolled_back = publisher.publish(store)
        rollback_manifest = json.loads(objects.get(f"releases/{rolled_back.release}/manifest.json") or b"{}")
        assert original_manifest["files"] == rollback_manifest["files"]
        assert original_manifest["content"] == rollback_manifest["content"]
        assert objects.get(f"releases/{rolled_back.release}/index.json") == original_index
    finally:
        store.close()


def test_publish_does_not_hold_the_store_lock_across_object_writes(tmp_path: Path) -> None:
    store = LiveStore.create(tmp_path / "loft.db", app_version="test")
    try:
        _seed(store)
        observed: list[tuple[bool, bool]] = []

        class _ProbingObjects(_MemoryObjects):
            @override
            def put(self, key: str, body: bytes, *, content_type: str) -> None:
                observed.append((lock_held(store.lock), store.connection.in_transaction))
                super().put(key, body, content_type=content_type)

        ReleasePublisher(_ProbingObjects(), clock=lambda: NOW).publish(store)
        assert observed and all(not held and not transaction for held, transaction in observed)
    finally:
        store.close()


def test_r2_store_signs_requests_and_speaks_the_s3_subset() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
    pages = [
        b'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>true</IsTruncated><NextContinuationToken>next</NextContinuationToken><Contents><Key>releases/a/manifest.json</Key></Contents></ListBucketResult>',
        b'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>false</IsTruncated><Contents><Key>releases/b/manifest.json</Key></Contents></ListBucketResult>',
    ]

    def transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> S3Response:
        calls.append((method, url, headers, body))
        if method == "GET" and "list-type=2" in url:
            return S3Response(200, pages[0] if "continuation-token=" not in url else pages[1])
        if method == "GET" and url.endswith("/missing"):
            return S3Response(404, b"")
        return S3Response(200, b"{}")

    store = R2Store(
        R2Config(
            endpoint="https://acct.r2.cloudflarestorage.com/",
            bucket="the-loft-archive",
            access_key="access-key",
            secret_key="secret-key",
        ),
        transport=transport,
        clock=lambda: NOW,
    )
    store.put("releases/a/index.json", b'{"ok":true}', content_type="application/json")
    assert calls[-1][0] == "PUT"
    assert calls[-1][1] == "https://acct.r2.cloudflarestorage.com/the-loft-archive/releases/a/index.json"
    assert calls[-1][2]["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=access-key/")
    assert calls[-1][2]["x-amz-content-sha256"]
    assert calls[-1][3] == b'{"ok":true}'
    assert store.get("missing") is None
    assert store.list("releases/") == ("releases/a/manifest.json", "releases/b/manifest.json")
    store.delete("releases/a/index.json")
    assert calls[-1][0] == "DELETE"
    with pytest.raises(R2StoreError, match="not configured"):
        R2Store.from_env({})


def test_a_failed_remote_verification_discards_the_candidate_and_keeps_the_old_release() -> None:
    store = LiveStore.in_memory(app_version="test")
    try:
        _seed(store)
        objects = _MemoryObjects()
        publisher = ReleasePublisher(objects, clock=lambda: NOW)
        old = publisher.publish(store, release="20261215T110000000000Z")

        candidate = "20261215T120000000000Z"
        with pytest.raises(RuntimeError, match="remote serves the old"):
            publisher.publish(
                store,
                release=candidate,
                verify=lambda _release: (_ for _ in ()).throw(RuntimeError("remote serves the old")),
            )
        assert objects.get(f"releases/{candidate}/manifest.json") is None
        assert not [key for key in objects.objects if key.startswith(f"releases/{candidate}/")]
        assert objects.get(f"releases/{old.release}/manifest.json") is not None
        assert objects.get(f"releases/{old.release}/index.json") is not None

        retried = publisher.publish(store, release=candidate, verify=lambda release: None)
        assert retried.release == candidate
        assert objects.get(f"releases/{candidate}/manifest.json") is not None
        assert not [key for key in objects.objects if key.startswith(f"releases/{old.release}/")]
    finally:
        store.close()


def test_remote_release_verification_checks_the_live_manifest_release() -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def transport(url: str, headers: dict[str, str]) -> S3Response:
        seen.append((url, headers))
        return S3Response(200, b'{"release": "r-new", "seq": 3, "published_at": "now"}')

    verify_remote_release(
        "r-new",
        remote_url="https://loft.example/",
        service_token="token-1",
        transport=transport,
    )
    assert seen == [
        (
            "https://loft.example/internal/release",
            {
                "Authorization": "Bearer token-1",
                "Accept": "application/json",
                "User-Agent": "the-loft-publisher",
            },
        )
    ]
    with pytest.raises(R2StoreError, match="expected 'r-new'"):
        verify_remote_release(
            "r-new",
            remote_url="https://loft.example",
            service_token="token-1",
            transport=lambda url, headers: S3Response(200, b'{"release": "r-old"}'),
        )
    with pytest.raises(R2StoreError, match="needs THE_LOFT_REMOTE_URL"):
        verify_remote_release("r-new", remote_url="", service_token="")
