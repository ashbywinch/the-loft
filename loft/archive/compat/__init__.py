"""The compatibility exporter — the old-shape identity tables, from the DB.

TECHSPEC/08 §19.4 and REWRITE-PLAN B1: from the flip the DB is the write
source, but the old readers still parse the archive's own tables. After every
identity write the service calls this exporter, which rewrites
`people.json` (with its relationships), `places.json`, `orgs.json` and
`themes.json` in the archive's append-only, versioned form. A table identical
to the last file writes nothing — no byte-identical versions.

The proposed queue is the same surface's second half (B3b): the queue files
follow the rows, through `ProposedCompatibility`.

The mapping is `identity_map`'s reverse: a confirmed record with a
recollection/inference basis below certainty is the old `estimated` status,
and the model's basis/confidence pair is not part of the old wire shape. A
`rejected` or merged-away record is excluded from browse."""

from __future__ import annotations

from loft.archive.compat.compatibility_export import CompatibilityExport
from loft.archive.compat.legacy_basis import legacy_basis
from loft.archive.compat.legacy_org import legacy_org
from loft.archive.compat.legacy_person import legacy_person
from loft.archive.compat.legacy_place import legacy_place
from loft.archive.compat.legacy_record import legacy_record
from loft.archive.compat.legacy_relationship import legacy_relationship
from loft.archive.compat.legacy_status import legacy_status
from loft.archive.compat.legacy_theme import legacy_theme
from loft.archive.compat.theme_status import theme_status

__all__ = [
    "CompatibilityExport",
    "legacy_basis",
    "legacy_org",
    "legacy_person",
    "legacy_place",
    "legacy_record",
    "legacy_relationship",
    "legacy_status",
    "legacy_theme",
    "theme_status",
]
