"""The generic object stand-in."""

from __future__ import annotations

import html


class PlaceholderObject:
    """The generic object stand-in — a framed item. Never a family-specific
    shape: the app knows artifact types, not the family's objects."""

    def __init__(self, label: str, year: str) -> None:
        self.label: str = label
        self.year: str = year

    def svg(self) -> str:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">'
            '<rect width="400" height="300" rx="12" fill="#b7c0c9"/>'
            '<rect x="60" y="40" width="280" height="220" rx="6" fill="none" stroke="#fff" stroke-width="4"/>'
            '<text x="200" y="165" text-anchor="middle" font-family="serif" font-size="22" '
            f'fill="#37424b">{self.label}</text>'
            '<text x="200" y="195" text-anchor="middle" font-family="serif" font-size="16" '
            f'fill="#37424b">{html.escape(str(self.year), quote=True)}</text>'
            "</svg>"
        )
