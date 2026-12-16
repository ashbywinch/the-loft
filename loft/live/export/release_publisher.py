"""The dated R2 release publisher — snapshot, upload files, manifest last, trim old."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import ClassVar

from loft.live.export.object_store import ObjectStore
from loft.live.export.publish_report import PublishReport
from loft.live.export.release_manifest import ReleaseManifest
from loft.live.export.snapshot import Snapshot
from loft.live.store import LiveStore


class ReleasePublisher:
    """Publish the database snapshot as the newest complete R2 release."""

    RELEASE_ROOT: ClassVar[str] = "releases/"
    MANIFEST: ClassVar[str] = "manifest.json"

    def __init__(self, objects: ObjectStore, *, clock: Callable[[], datetime] | None = None) -> None:
        self.objects: ObjectStore = objects
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))

    def publish(self, store: LiveStore, *, release: str | None = None) -> PublishReport:
        """Snapshot the DB under its lock, upload outside it, manifest last, trim old."""
        now = self._clock().astimezone(UTC)
        release_id = release or now.strftime("%Y%m%dT%H%M%S%fZ")
        snapshot = Snapshot.capture(store, now=now)
        prefix = f"{self.RELEASE_ROOT}{release_id}/"
        uploaded = 0
        reused = 0
        for file in snapshot.files:
            key = prefix + file.path
            if self.objects.get(key) == file.body:
                reused += 1
                continue
            self.objects.put(key, file.body, content_type=file.content_type)
            uploaded += 1
        manifest = ReleaseManifest.build(
            release=release_id,
            seq=snapshot.seq,
            published_at=snapshot.published_at,
            files=snapshot.files,
            content=snapshot.content,
        )
        manifest_key = prefix + self.MANIFEST
        manifest_body = manifest.to_bytes()
        if self.objects.get(manifest_key) != manifest_body:
            self.objects.put(manifest_key, manifest_body, content_type="application/json; charset=utf-8")
            uploaded += 1
        else:
            reused += 1
        deleted = self._trim(release_id)
        return PublishReport(release=release_id, uploaded=uploaded, reused=reused, deleted=deleted)

    def _trim(self, keep: str) -> int:
        """Delete every older release folder — only once the new manifest is live."""
        release_ids: set[str] = set()
        for key in self.objects.list(self.RELEASE_ROOT):
            parts = key.removeprefix(self.RELEASE_ROOT).split("/", 1)
            if len(parts) == 2 and parts[1] and parts[0] != keep:
                release_ids.add(parts[0])
        deleted = 0
        for release_id in sorted(release_ids):
            prefix = f"{self.RELEASE_ROOT}{release_id}/"
            for key in self.objects.list(prefix):
                self.objects.delete(key)
                deleted += 1
        return deleted
