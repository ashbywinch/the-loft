"""The child rows a kind owns — entries that belong to one of its records."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChildRows:
    """A kind's child rows, written with its record and removed with it.

    ``write`` reads the record (a theme's `items` become the child table's
    ordinal edges); ``clear`` needs only the parent's id, because the delete
    path has no record left to read.
    """

    write: Callable[[sqlite3.Connection, Any], None]
    clear: Callable[[sqlite3.Connection, str], None]
