"""The stand-in family — the honest SVG placeholders for scans that live
outside the repo (the archive's real images are never committed, AGENTS.md).

Used by ``tools/publish`` (a sidecar references a scan that isn't in the
archive) — one copy of the placeholder logic, never duplicated. A placeholder
is honest: it is visibly a stand-in (paper, photo frame, object) so a reader
never mistakes it for the artifact. When a real scan lands in the archive,
publish copies it instead.

One file per class, named after the class: the paper, the photo frame (which
owns the family's palette), the object, and the avatar. ``asset_svg`` is the
publish-side seam: it reads the item's type and label and picks the stand-in.
"""

from loft.archive.placeholders.asset_svg import asset_svg
from loft.archive.placeholders.avatar import PlaceholderAvatar
from loft.archive.placeholders.object import PlaceholderObject
from loft.archive.placeholders.paper import PlaceholderPaper
from loft.archive.placeholders.photo import PlaceholderPhoto

__all__ = ["PlaceholderAvatar", "PlaceholderObject", "PlaceholderPaper", "PlaceholderPhoto", "asset_svg"]
