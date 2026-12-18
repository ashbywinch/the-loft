"""The avatar stand-in for a person without a real portrait."""

from __future__ import annotations

from loft.archive.placeholders.photo import PlaceholderPhoto
from loft.records.records import Person


class PlaceholderAvatar:
    """The avatar stand-in for a person without a real portrait — a round
    tile in the photo palette, showing the person's initials."""

    def __init__(self, person: Person) -> None:
        self.initials: str = _initials_of(person.name)
        self.fill: str = PlaceholderPhoto.fill_for(_hue_for(person))

    def svg(self) -> str:
        initials = (
            '<text x="60" y="72" text-anchor="middle" font-family="Georgia, serif" '
            f'font-size="34" fill="#4c3d2c">{self.initials}</text>'
        )
        return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">
  <rect width="120" height="120" rx="60" fill="{self.fill}"/>
  {initials}
</svg>"""


def _initials_of(name: str) -> str:
    """The first initials of the alpha words in a name, at most two — a word
    is split on whitespace only, so a hyphenated name ('Jean-Claude') counts
    once and a parenthetical ('Marta (Ida)') is not part of it."""
    words = [word for word in name.split() if word[0].isalpha()]
    return "".join(word[0].upper() for word in words[:2]) or "?"


def _hue_for(person: Person) -> str:
    """The person's chosen hue, or a stable one derived from the id — the
    palette's declaration order is the rotation, so the same person keeps the
    same colour on every publish."""
    if person.hue:
        return person.hue
    palette = tuple(PlaceholderPhoto.FILLS)
    return palette[sum(ord(c) for c in person.id) % len(palette)]
