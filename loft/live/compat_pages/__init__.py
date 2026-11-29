"""The page compatibility exporter — the old work files a correction writes.

TECHSPEC/08 §19.4 and REWRITE-PLAN B4a: from the flip the drawn lines and the
reading are blobs in the DB, but the review surface and the worker still read
`<page>.row-adjustments.json` (the lines, as drawn) and
`<page>.rows-adjusted.json` (the rows they made). After a correction this
exporter writes both from the stored blobs — the drawn bytes exactly as
stored, and the rows derived the same way the correction derives them, so the
files are byte-identical to the old writer's."""

from __future__ import annotations

from loft.live.compat_pages.adjusted_rows import adjusted_rows
from loft.live.compat_pages.page_compatibility import PageCompatibility
from loft.live.compat_pages.page_export_error import PageExportError

__all__ = ["adjusted_rows", "PageCompatibility", "PageExportError"]
