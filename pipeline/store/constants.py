"""The constants shared by this package's records."""

from __future__ import annotations

import re

# The version suffix pattern: "base-42.json" captures 42.
VERSION_SUFFIX = re.compile(r"-(\d+)\.json$")
