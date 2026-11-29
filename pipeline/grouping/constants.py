"""The constants shared by this package's records."""

from __future__ import annotations

import re

PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?(\d{1,3})\s*[.)]?\s*$", re.IGNORECASE)
