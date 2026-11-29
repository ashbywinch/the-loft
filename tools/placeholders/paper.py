"""The paper stand-in for a letter/document page."""

from __future__ import annotations


class PlaceholderPaper:
    """The paper stand-in for a letter/document page — honest: visibly a
    stand-in, never mistaken for the artifact."""

    # The ruled-paper look, tuned once: 11 hand-written lines, the first at
    # y=40, 22px apart; each line's gentle wave starts 40px in and steps 10px
    # every 3 lines.
    _LINE_COUNT = 11
    _FIRST_LINE_Y = 40
    _LINE_SPACING = 22
    _WAVE_X_BASE = 40
    _WAVE_X_STEP = 10
    _WAVE_CYCLE_LINES = 3

    def __init__(self, page_no: int, n_pages: int) -> None:
        self.page_no: int = page_no
        self.n_pages: int = n_pages

    def svg(self) -> str:
        lines = "\n".join(
            f'<path d="M24 {self._FIRST_LINE_Y + i * self._LINE_SPACING} '
            f"q {self._WAVE_X_BASE + (i % self._WAVE_CYCLE_LINES) * self._WAVE_X_STEP} "
            f'-6 220 -2" '
            f'stroke="#8a7a63" stroke-width="2.4" fill="none" stroke-linecap="round" opacity="0.55"/>'
            for i in range(self._LINE_COUNT)
        )
        return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 420">
  <rect width="320" height="420" rx="6" fill="#f3ead6"/>
  <rect x="10" y="10" width="300" height="400" rx="4" fill="none" stroke="#d8c9a8"/>
  {lines}
  <text x="24" y="30" font-family="Georgia, serif" font-size="15" fill="#5b4c3a">{self.page_no} / {self.n_pages}</text>
</svg>"""
