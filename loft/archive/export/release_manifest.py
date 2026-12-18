"""The read-model release manifest — written last, the completeness witness."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, ClassVar

from loft.archive.export.read_model_file import ReadModelFile
from loft.archive.export.release_file_digest import ReleaseFileDigest


@dataclass(frozen=True)
class ReleaseManifest:
    """The dated release's manifest: identity, cursor, files and content shas."""

    SCHEMA: ClassVar[int] = 1

    release: str
    seq: int
    published_at: str
    files: tuple[ReleaseFileDigest, ...]
    content: tuple[str, ...]

    @classmethod
    def build(
        cls,
        *,
        release: str,
        seq: int,
        published_at: str,
        files: Iterable[ReadModelFile],
        content: Iterable[str],
    ) -> ReleaseManifest:
        digests = tuple(
            ReleaseFileDigest.of(file.path, file.body) for file in sorted(files, key=lambda item: item.path)
        )
        return cls(
            release=release,
            seq=seq,
            published_at=published_at,
            files=digests,
            content=tuple(sorted({sha for sha in content if sha})),
        )

    def digest(self, path: str) -> ReleaseFileDigest | None:
        """The manifest's digest for one release-relative path, or None."""
        return next((entry for entry in self.files if entry.path == path), None)

    def to_dict(self) -> dict[str, Any]:
        """The manifest's wire form — a JSON object; files keyed by path."""
        # lucidlint: ignore record-shape the manifest URL file is the wire; the keys are its contract
        return {
            "schema": self.SCHEMA,
            "release": self.release,
            "seq": self.seq,
            "published_at": self.published_at,
            "files": {entry.path: entry.to_dict() for entry in self.files},
            "content": list(self.content),
        }

    def to_bytes(self) -> bytes:
        """The manifest's UTF-8 JSON bytes."""
        return (json.dumps(self.to_dict(), indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
