"""The constants shared by this package's records."""

from __future__ import annotations

import re

BATCH_ID = re.compile(r"^[A-Za-z0-9-]+$")
