"""one_transaction."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def one_transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Make the statements inside land together, or not at all.

    The connection is autocommit (``database.py`` opens it with
    ``isolation_level=None``), so without this the person row and its
    residences would commit separately and a failure between them would leave
    one half written. A caller already inside a transaction — a change's
    ``BEGIN IMMEDIATE``, the replay's — is joined, never nested (SQLite
    refuses a second ``BEGIN``); there the caller owns the commit and the
    rollback. This guard adds a rollback only when it opened the transaction
    itself, and lets every exception through either way.
    """
    owns = not connection.in_transaction
    if owns:
        connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if owns:
            connection.execute("ROLLBACK")
        raise
    else:
        if owns:
            connection.execute("COMMIT")
