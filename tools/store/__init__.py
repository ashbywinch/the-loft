"""Append-only file store for the archive.

The archive is immutable by requirement (docs/PRD/PRD.md — append-only): a file,
once written, is never edited or deleted; a change is a new file that
supersedes it (docs/archive-durability.md). This module is the single write path so
the invariant is enforced, not hoped for. Tests inject ``MemoryStore``, which
fails on any write to an existing path — an accidental in-place edit fails the
test that caused it."""

from __future__ import annotations

from tools.store.disk_store import DiskStore
from tools.store.file_store import FileStore
from tools.store.immutable_store_error import ImmutableStoreError
from tools.store.memory_store import MemoryStore
from tools.store.store_error import StoreError

__all__ = ["StoreError", "ImmutableStoreError", "FileStore", "DiskStore", "MemoryStore"]
