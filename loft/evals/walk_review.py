"""The layout contact sheets: every stored layout drawn onto
its own scan — the instrument that catches GEOMETRICALLY wrong but
STRUCTURALLY valid layouts. The gates cannot catch page-01's class of
fault (boxes pass validation yet sit off the handwriting); only eyes
can, and eyes need the boxes rendered on the ink.

Usage: PYTHONPATH=. .venv/bin/python -m pipeline.evals.walk_review [batch_id ...]
Writes work/<batch>/ocr-guess/layout-sheets/<page>.png and prints one
line per boxed page.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

from loft.live.pipeline_store import PipelineStore
from loft.pipeline.artefacts import BatchArtefacts
from loft.pipeline.layout import Layout, load_layout_store
from loft.records.loft_paths import LoftPaths


def annotate_page(image_path: Path, layout: Layout, out_path: Path) -> int:
    """Draw the layout's line boxes (red, indexed) on the page image."""
    max_sheet_width = 1600  # vision-legible; scans here are 3000-4000px
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        scale = min(1.0, max_sheet_width / im.width)
        if scale < 1.0:
            im = im.resize((round(im.width * scale), round(im.height * scale)))
        draw = ImageDraw.Draw(im)
        n = 0
        for line in layout.lines:
            if not line.box:
                continue
            x0, y0, x1, y1 = (v * scale for v in line.box)
            draw.rectangle([x0, y0, x1, y1], outline=(255, 0, 0), width=3)
            draw.text((x0 + 4, y0 + 2), str(line.index), fill=(255, 0, 0))
            n += 1
        out_path.parent.mkdir(parents=True, exist_ok=True)
        im.save(out_path)
        return n


def main(argv: list[str] | None = None) -> int:
    batches = argv if argv else [p.name for p in sorted(LoftPaths.WORK_DIR.iterdir()) if p.is_dir()]
    store = PipelineStore(LoftPaths.WORK_DIR)
    for batch in batches:
        artefacts = BatchArtefacts(LoftPaths.WORK_DIR, batch)
        guess_dir = artefacts.guess_dir
        if not guess_dir.is_dir():
            continue
        sheets = guess_dir / "layout-sheets"
        for layout_path in sorted(guess_dir.glob(f"*{Layout.SUFFIX}")):
            page = layout_path.name.replace(Layout.SUFFIX, "")
            image_path = artefacts.oriented(f"{page}.jpg")
            if not image_path.is_file():
                continue
            try:
                layout = load_layout_store(store, str(layout_path.relative_to(LoftPaths.WORK_DIR)))
            # lucidlint: ignore broad-except the per-page boundary: one unloadable layout is reported and skipped
            except Exception as exc:
                print(f"{batch}/{page}: UNLOADABLE ({exc})")
                continue
            n = annotate_page(image_path, layout, sheets / f"{page}.png")
            print(f"{batch}/{page}: {n} boxes -> {sheets / (page + '.png')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
