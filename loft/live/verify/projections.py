"""Projections."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import ClassVar

from loft.live.tables import Tables


class Projections:
    """The projection tables the rebuild replays and the digest covers.

    The search index is rebuilt too, but it is a regenerable cache outside the
    backup contract; `SearchIndex.digest` is its equality check
    (TECHSPEC/07 §18.8)."""

    TABLES: ClassVar[tuple[str, ...]] = (
        "people",
        "person_residences",
        "places",
        "orgs",
        "themes",
        "theme_items",
        "relationships",
        "items",
        "item_refs",
        "item_assets",
        "item_content",
        "documents",
        "document_pages",
        "batches",
        "scans",
        "pages",
        "readings",
        "page_rows",
        "page_row_links",
        "row_checks",
        "row_adjustments",
        "review_sessions",
        "review_messages",
        "review_decisions",
        "assets",
        "aliases",
        "claims",
        "withdrawals",
        "commands",
        "jobs",
        "accounts",
    )

    @classmethod
    def digest(cls, connection: sqlite3.Connection) -> str:
        """A stable sha over every projection row, in rowid order.

        The search index is not here: it is a regenerable cache outside the
        backup contract (TECHSPEC/07 §18.8), and the rebuild gate compares it
        through `SearchIndex.digest` instead."""
        digest = hashlib.sha256()
        for table in cls.TABLES:
            digest.update(table.encode("utf-8"))
            for row in Tables.by_name(table)(connection).all_in_rowid_order():
                digest.update(json.dumps(dict(row), sort_keys=True, default=str).encode("utf-8"))
        return digest.hexdigest()
