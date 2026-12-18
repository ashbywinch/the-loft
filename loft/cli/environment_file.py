"""The checkout's `.env` file — enable the database read flag in place.

The flip's switch is `LOFT_READ_DB` (`loft/live/paths.py`). The server and
worker launch through `scripts/loft` / `make serve`, both of which source the
checkout's `.env`, so that file is the switch's durable home. Rewriting it
preserves every other setting and the file's permission bits (it carries the
family's secrets).
"""

from __future__ import annotations

import re
from pathlib import Path

from loft.live.atomic import atomic_write


class EnvironmentFile:
    """One checkout `.env`; changing `LOFT_READ_DB` touches no other line."""

    KEY = "LOFT_READ_DB"
    ENABLED = "1"
    _FLAG_LINE = re.compile(r"^([ \t]*(?:export[ \t]+)?)LOFT_READ_DB[ \t]*=.*$")

    def __init__(self, path: Path) -> None:
        self.path: Path = Path(path)

    def enable_database_reads(self) -> bool:
        """Set `LOFT_READ_DB=1` in place; return whether the bytes changed."""
        original = self.path.read_text(encoding="utf-8")
        lines = original.splitlines(keepends=True)
        rewritten: list[str] = []
        seen = False
        for line in lines:
            body = line.rstrip("\r\n")
            ending = line[len(body) :]
            match = self._FLAG_LINE.match(body)
            if match is None:
                rewritten.append(line)
                continue
            if seen:
                continue
            rewritten.append(f"{match.group(1)}{self.KEY}={self.ENABLED}{ending or '\n'}")
            seen = True
        if not seen:
            if rewritten and not rewritten[-1].endswith(("\n", "\r")):
                rewritten[-1] += "\n"
            rewritten.append(f"{self.KEY}={self.ENABLED}\n")
        updated = "".join(rewritten)
        if updated == original:
            return False
        mode = self.path.stat().st_mode & 0o7777
        atomic_write(self.path, updated, mode=mode)
        return True
