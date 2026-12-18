"""theme_status."""

from __future__ import annotations

from loft.records.theme import Theme


def theme_status(theme: Theme) -> str:
    """The theme's disposition — its wire record carries it in the body."""
    return str(theme.to_dict().get("status", "confirmed"))
