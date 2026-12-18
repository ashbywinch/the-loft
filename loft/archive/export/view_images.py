"""Render every source page and item image into its one view image."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

from loft.archive.export.media_source import MediaSource
from loft.archive.export.view_image import ViewImage
from loft.pipeline.artefacts import BatchArtefacts


class ViewImages:
    """Resolve sources on the big disk and render their content-addressed views."""

    WEBP_CONTENT_TYPE = "image/webp"
    SVG_CONTENT_TYPE = "image/svg+xml"
    RASTER_MIMES = ("image/jpeg", "image/png", "image/webp")

    def __init__(self, work_dir: Path, archive_dir: Path, allowed_roots: Iterable[Path] = ()) -> None:
        self.work_dir: Path = work_dir
        self.archive_dir: Path = archive_dir
        self.allowed_roots: tuple[Path, ...] = tuple(allowed_roots)

    def render(self, sources: Iterable[MediaSource]) -> tuple[ViewImage, ...]:
        images: list[ViewImage] = []
        for source in sources:
            images.append(self._render_one(source))
        return tuple(images)

    def _render_one(self, source: MediaSource) -> ViewImage:
        if source.kind == "page":
            path = self._page_source(source)
            body = BatchArtefacts.render_view_bytes(path)
            content_type = self.WEBP_CONTENT_TYPE
        elif source.mime == self.SVG_CONTENT_TYPE:
            path = self._inside(self.archive_dir, source.source)
            if not path.is_file():
                raise FileNotFoundError(path)
            body = path.read_bytes()
            content_type = self.SVG_CONTENT_TYPE
        elif source.mime in self.RASTER_MIMES:
            path = self._inside(self.archive_dir, source.source)
            if not path.is_file():
                raise FileNotFoundError(path)
            body = BatchArtefacts.render_view_bytes(path)
            content_type = self.WEBP_CONTENT_TYPE
        else:
            raise ValueError(f"unsupported media source mime: {source.mime!r}")
        return ViewImage(
            kind=source.kind,
            key=source.key,
            sha256=hashlib.sha256(body).hexdigest(),
            content_type=content_type,
            body=body,
        )

    def _page_source(self, source: MediaSource) -> Path:
        parts = source.key.split("/", 1)
        if len(parts) == 2:
            batch_id, page_name = parts
            oriented = self._inside(self.work_dir, f"{batch_id}/oriented/{page_name}")
            if oriented.is_file():
                return oriented
        path = self._resolve_input(source.source)
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    def _inside(self, base: Path, relative: str) -> Path:
        if Path(relative).is_absolute():
            raise ValueError(f"media source must be relative to {base}: {relative!r}")
        resolved = (base / relative).resolve()
        if not resolved.is_relative_to(base.resolve()):
            raise ValueError(f"media source escapes {base}: {relative!r}")
        return resolved

    def _resolve_input(self, raw: str) -> Path:
        candidate = Path(raw)
        roots = (self.work_dir.resolve(), self.archive_dir.resolve(), *(root.resolve() for root in self.allowed_roots))
        if not candidate.is_absolute():
            candidates = [(root / candidate).resolve() for root in roots]
            candidate = next((path for path in candidates if path.exists()), candidates[0])
        resolved = candidate.resolve()
        if not any(resolved.is_relative_to(root) for root in roots):
            raise ValueError(f"media source is outside the allowed roots: {raw!r}")
        return resolved
