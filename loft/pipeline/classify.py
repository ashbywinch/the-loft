"""Content routing for batches: the ATmodel
(TECHSPEC §16.14; docs/PLAN/page-categories.md).

One small call per raw page names what it is — a photograph, printed writing,
handwriting, a postcard face, a form, or a drawing — and, for the two page
shapes that may be either, how its writing was made (printed or handwritten).
The reader that sees the page names it (user, 2026-10-26: the local CLIP
classifier and its torch stack are gone).

The category decides the read (`read_route`): photographs and drawings are not
read; printed pages take one direct transcription; handwriting and handwritten
postcard faces take the row pipeline; a form is read as structure. The old
tesseract strong-word density route is gone: the category answers "printed or
handwriting" before any OCR runs.

Usage:
    python -m pipeline.classify <batch-id>
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker
from loft.live.pipeline_store import PipelineStore
from loft.live.registry import RegistryError, load_batch
from loft.pipeline.page_classifier import PageClassifier
from loft.records.loft_paths import LoftPaths
from loft.records.page_classification import PageClassification


def classify_pages(
    pages: list[Path],
    classifier: Callable[[Path], PageClassification],
    root: Path,
    # lucidlint: ignore record-shape the classify map is path -> PageClassification; the value names each entry (#163)
) -> dict[str, PageClassification]:
    """One classification per page keyed by its path RELATIVE to the pile root
    (the registry's key space — basenames collide for piles with subfolders)."""
    return {str(page.relative_to(root)): classifier(page) for page in pages}


def run_classify(
    batch_id: str,
    *,
    registry_dir: Path = LoftPaths.REGISTRY_DIR,
    work_dir: Path = LoftPaths.WORK_DIR,
    classifier: Callable[[Path], PageClassification] | None = None,
    reclassify: Collection[str] = (),
) -> Path:
    """Classify a batch's RAW pages (before orientation — photos need neither).

    Idempotent: a page with a classification is left alone, and the call is a
    no-op when every page has one. ``reclassify`` names pages whose record is
    stale (a classification from before the category vocabulary, which cannot
    route a read); those are classified again and the file is rewritten with
    the new answers merged in."""
    record = load_batch(batch_id, registry_dir)
    folder = record.path
    pages = sorted((folder / rel) for rel in record.pages)
    if not pages:
        raise RegistryError(f"batch {batch_id} has no registered pages")
    classify_path = work_dir / batch_id / "classify.json"
    store = PipelineStore(work_dir)
    store_path = str(classify_path.relative_to(work_dir))
    existing: dict[str, Any] = json.loads(store.read_latest(store_path)) if store.exists(store_path) else {}
    todo = [
        page
        for page in pages
        if str(page.relative_to(folder)) not in existing or str(page.relative_to(folder)) in set(reclassify)
    ]
    if not todo:
        return classify_path
    classify = classifier if classifier is not None else PageClassifier().classify
    results = classify_pages(todo, classify, folder)
    merged = {**existing, **{name: result.to_dict() for name, result in results.items()}}
    classify_path.parent.mkdir(parents=True, exist_ok=True)
    store.write(store_path, json.dumps(merged, indent=1, ensure_ascii=False) + "\n")
    return classify_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="classify", description="Content routing for a batch")
    parser.add_argument("batch_id")
    args = parser.parse_args(argv)
    try:
        classify_path = run_classify(args.batch_id)
        store = PipelineStore(LoftPaths.WORK_DIR)
        results = json.loads(store.read_latest(str(classify_path.relative_to(LoftPaths.WORK_DIR))))
    except RegistryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    kinds: dict[str, int] = dict(Counter(str(page["kind"]) for page in results.values()))
    print(f"classified {len(results)} page(s): {kinds}")
    print(f"-> {classify_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
