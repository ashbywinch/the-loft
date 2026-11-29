"""The photo-frame stand-in — and the stand-in family's one palette."""

from __future__ import annotations


class PlaceholderPhoto:
    """The photo-frame stand-in for a missing photo.

    ``FILLS`` is the stand-in family's palette (the avatar draws on it too),
    declared in the stable-hue order: a person without a hand-picked hue
    rotates through it by id, so the same person keeps the same colour on
    every publish. A hue outside the palette is a data error, never a silent
    default — that would hide a bad record."""

    FILLS = {
        "amber": "#e8c39a",
        "lilac": "#c9bcd6",
        "rose": "#e0b8b0",
        "sage": "#b9c4a4",
        "sky": "#aec9d6",
        "slate": "#b7c0c9",
    }

    def __init__(self, label: str, hue: str = "sky") -> None:
        self.label: str = label
        self.fill: str = self.fill_for(hue)

    @classmethod
    def fill_for(cls, hue: str) -> str:
        """The palette's colour for ``hue`` — the one place a hue resolves."""
        if hue not in cls.FILLS:
            raise ValueError(f"unknown placeholder hue: {hue!r} (one of {', '.join(cls.FILLS)})")
        return cls.FILLS[hue]

    def svg(self) -> str:
        caption = (
            '<text x="200" y="252" text-anchor="middle" font-family="Georgia, serif" '
            f'font-size="17" fill="#4c3d2c">{self.label}</text>'
        )
        return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect width="400" height="300" rx="8" fill="{self.fill}"/>
  <rect x="14" y="14" width="372" height="272" rx="6" fill="none" stroke="rgba(90,70,50,.35)"/>
  <circle cx="200" cy="120" r="42" fill="rgba(255,255,255,.5)"/>
  <rect x="120" y="196" width="160" height="14" rx="7" fill="rgba(255,255,255,.65)"/>
  {caption}
</svg>"""
