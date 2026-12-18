"""Atomic file publication — write-then-rename, the house rule for every
component that produces a file another component may read.

A consumer must never observe a half-written file: content is written to a
temporary sibling, flushed to disk, then renamed over the target — rename
within a filesystem is atomic (POSIX). Callers keep their own invariants
(append-only checks, locking) before calling; this helper guarantees only
that the target appears complete or not at all.
"""

from __future__ import annotations

import os
from pathlib import Path


def _fsync_directory(directory: Path) -> None:
    """Flush a directory's own entries — the rename's durability."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path: Path, content: str | bytes, *, mode: int | None = None) -> None:
    """Write ``content`` to ``path`` atomically (temp sibling + fsync + rename).

    *mode* preserves an existing file's permission bits (a secret-bearing
    `.env`); absent, the kernel applies the process umask at creation."""
    # Temp-sibling naming: retry a few times with fresh entropy — a collision
    # means another writer grabbed the name (O_EXCL makes it visible, never
    # dangerous); a new file is created 0o666 so the kernel applies the process
    # umask at creation (see the note below).
    temp_name_attempts = 8
    temp_name_random_bytes = 8
    new_file_mode = 0o666
    data = content.encode("utf-8") if isinstance(content, str) else content
    path.parent.mkdir(parents=True, exist_ok=True)
    # O_EXCL + 0o666: the kernel applies the current umask atomically at
    # creation, so the published file keeps the umask-derived mode WITHOUT
    # the process-global os.umask() dance — which zeroed the process umask
    # for a window, letting a concurrent file creation publish 0o666
    # (world-readable) in an archive of intimate family letters.
    tmp = None
    fd = -1
    for _ in range(temp_name_attempts):
        candidate = path.parent / f".{path.name}.{os.urandom(temp_name_random_bytes).hex()}.tmp"
        # create a restricted temp when preserving a mode: never expose a
        # secret-bearing target's sibling wider than the target while writing
        creation_mode = new_file_mode if mode is None else 0o600
        try:
            fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, creation_mode)
            tmp = candidate
            break
        except FileExistsError:
            continue
    if tmp is None or fd < 0:
        raise FileExistsError(f"could not create a unique temp sibling for {path}")
    try:
        if mode is not None:
            os.fchmod(fd, mode & 0o7777)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        # the bytes are durable once the file is fsynced; the NAME is durable
        # only when its directory entry is — a crash can otherwise leave the
        # old name (or no name) after the caller was told the file was written
        _fsync_directory(path.parent)
    # BaseException guarantees temp cleanup on EVERY exit path (incl.
    # KeyboardInterrupt), then re-raises
    except BaseException:
        _ = tmp.unlink(missing_ok=True)
        raise
