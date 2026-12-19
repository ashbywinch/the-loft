"""The dated R2 release publisher — snapshot, upload files, manifest last, trim old."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, ClassVar

from loft.archive.export.media_entry import MediaEntry
from loft.archive.export.object_store import ObjectStore
from loft.archive.export.publish_report import PublishReport
from loft.archive.export.r2_store_error import R2StoreError
from loft.archive.export.read_model_file import ReadModelFile
from loft.archive.export.release_manifest import ReleaseManifest
from loft.archive.export.snapshot import Snapshot
from loft.archive.export.view_image import ViewImage
from loft.archive.export.view_images import ViewImages
from loft.live.store import LiveStore


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


class ReleasePublisher:
    """Publish the database snapshot as the newest complete R2 release."""

    RELEASE_ROOT: ClassVar[str] = "releases/"
    MANIFEST: ClassVar[str] = "manifest.json"
    MEDIA_ROOT: ClassVar[str] = "media/"

    def __init__(
        self,
        objects: ObjectStore,
        *,
        clock: Callable[[], datetime] | None = None,
        view_images: ViewImages | None = None,
    ) -> None:
        self.objects: ObjectStore = objects
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
        self.view_images: ViewImages | None = view_images

    def publish(
        self,
        store: LiveStore,
        *,
        release: str | None = None,
        verify: Callable[[str], None] | None = None,
    ) -> PublishReport:
        """Snapshot the DB under its lock, upload and verify files, manifest
        last, verify the live release, then trim the old release.

        ``verify`` runs after the manifest lands and before any older release
        is trimmed. If it raises, the candidate manifest and files are removed
        so the previous release stays current."""
        now = self._clock().astimezone(UTC)
        release_id = release or now.strftime("%Y%m%dT%H%M%S%fZ")
        snapshot = Snapshot.capture(store, now=now)
        media_uploaded = 0
        media_reused = 0
        media_bytes = 0
        media_images: tuple[ViewImage, ...] = ()
        files = snapshot.files
        content = snapshot.content
        if self.view_images is not None:
            media_images = self.view_images.render(snapshot.media)
            for image in {image.sha256: image for image in media_images}.values():
                key = f"{self.MEDIA_ROOT}{image.sha256}"
                if self.objects.get(key) == image.body:
                    media_reused += 1
                    continue
                self.objects.put(key, image.body, content_type=image.content_type)
                media_uploaded += 1
                media_bytes += len(image.body)
            files = (*snapshot.files, ReadModelFile("media.json", self._media_json(media_images)))
            content = tuple(sorted(set(snapshot.content) | {image.sha256 for image in media_images}))
        prefix = f"{self.RELEASE_ROOT}{release_id}/"
        uploaded = 0
        reused = 0
        for file in files:
            key = prefix + file.path
            if self.objects.get(key) == file.body:
                reused += 1
                continue
            self.objects.put(key, file.body, content_type=file.content_type)
            uploaded += 1
        for file in files:
            if self.objects.get(prefix + file.path) != file.body:
                raise R2StoreError(f"R2 object {prefix + file.path} did not read back as uploaded")
        manifest = ReleaseManifest.build(
            release=release_id,
            seq=snapshot.seq,
            published_at=snapshot.published_at,
            files=files,
            content=content,
        )
        manifest_key = prefix + self.MANIFEST
        manifest_body = manifest.to_bytes()
        if self.objects.get(manifest_key) != manifest_body:
            self.objects.put(manifest_key, manifest_body, content_type="application/json; charset=utf-8")
            uploaded += 1
        else:
            reused += 1
        if verify is not None:
            try:
                verify(release_id)
            except BaseException:
                self._discard(prefix)
                raise
        deleted = self._trim(release_id)
        return PublishReport(
            release=release_id,
            uploaded=uploaded,
            reused=reused,
            deleted=deleted,
            media_uploaded=media_uploaded,
            media_reused=media_reused,
            media_bytes=media_bytes,
        )

    @staticmethod
    def _media_json(images: tuple[ViewImage, ...]) -> bytes:
        pages: dict[str, Any] = {}
        assets: dict[str, Any] = {}
        media: dict[str, Any] = {}
        for image in images:
            entry = MediaEntry(image.sha256, image.content_type, len(image.body))
            target = pages if image.kind == "page" else assets
            target[image.key] = entry.to_dict()
            media[image.sha256] = entry.to_dict()
        # lucidlint: ignore record-shape the media.json envelope is the release wire
        return _json_bytes({"pages": pages, "assets": assets, "media": media})

    def _discard(self, prefix: str) -> None:
        """Remove an unverified candidate release so the previous one stays live."""
        manifest_key = prefix + self.MANIFEST
        self.objects.delete(manifest_key)
        for key in self.objects.list(prefix):
            self.objects.delete(key)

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
