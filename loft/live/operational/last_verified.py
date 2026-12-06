"""The last verified export marker and the continuity view over it."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar

from loft.live.tables import SyncStateTable


@dataclass(frozen=True)
class ContinuityWire:
    """The continuity record as the app reads it."""

    last_verified_export_at: str | None
    exported_through: int | None
    threshold_nights: int
    missed_nights: int | None


@dataclass(frozen=True)
class LastVerifiedExport:
    """The last nightly run that verified both the human archive and backup."""

    NAME: ClassVar[str] = "last_verified_export_at"

    exported_through: int
    at: str

    @classmethod
    def read(cls, connection: sqlite3.Connection) -> LastVerifiedExport | None:
        row = SyncStateTable(connection).select(cls.NAME)
        if row is None or row["at"] is None:
            return None
        return cls(exported_through=0 if row["seq"] is None else int(row["seq"]), at=str(row["at"]))

    @classmethod
    def write(cls, connection: sqlite3.Connection, *, exported_through: int, at: str) -> LastVerifiedExport:
        SyncStateTable(connection).replace((cls.NAME, exported_through, at, at))
        return cls(exported_through=exported_through, at=at)


@dataclass(frozen=True)
class Continuity:
    """What the surfaces show about the nightly job's last verified run."""

    last_verified_export_at: str | None
    exported_through: int | None
    threshold_nights: int = 1

    @classmethod
    def read(cls, connection: sqlite3.Connection, *, threshold_nights: int = 1) -> Continuity:
        marker = LastVerifiedExport.read(connection)
        if marker is None:
            return cls(last_verified_export_at=None, exported_through=None, threshold_nights=threshold_nights)
        return cls(
            last_verified_export_at=marker.at,
            exported_through=marker.exported_through,
            threshold_nights=threshold_nights,
        )

    def missed_nights(self, now: datetime) -> int | None:
        """Whole days since the last verified export; None means never."""
        if self.last_verified_export_at is None:
            return None
        try:
            last = datetime.fromisoformat(self.last_verified_export_at)
        except ValueError:
            return None
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        return max(0, (now - last).days)

    def wire(self, now: datetime) -> ContinuityWire:
        """The app's record — the marker plus the computed missed nights."""
        return ContinuityWire(
            last_verified_export_at=self.last_verified_export_at,
            exported_through=self.exported_through,
            threshold_nights=self.threshold_nights,
            missed_nights=self.missed_nights(now),
        )

    def to_dict(self, now: datetime) -> dict[str, Any]:
        """The wire record as a plain dict (the JSON writers' form)."""
        return asdict(self.wire(now))
