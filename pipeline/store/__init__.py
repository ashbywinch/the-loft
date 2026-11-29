"""Versioned pipeline store: append-only writes for the pipeline's working
data (layouts, guess text, orientation reports, registry records). Wraps
``DiskStore`` with versioned paths so a re-run never overwrites existing
data — the bad page-02 overwrite is mechanically impossible.

The versioning pattern matches the archive's ``versioned_path``: path
``ocr-guess/page-02.layout.json`` is version 1, subsequent versions are
``ocr-guess/page-02.layout-2.json``, ``-3.json``, etc. The reader reads the
highest existing version.

Usage::

    store = PipelineStore(WORK_DIR)
    store.write("ocr-guess/page-02.layout.json", content)  # v1
    store.write("ocr-guess/page-02.layout.json", content)  # v2 (new file)
    layout = store.read_latest("ocr-guess/page-02.layout.json")  # v2"""

from __future__ import annotations

from pipeline.store.constants import VERSION_SUFFIX
from pipeline.store.file_sha256 import file_sha256
from pipeline.store.pipeline_store import PipelineStore
from pipeline.store.text_sha256 import text_sha256
from pipeline.store.versioned_path import versioned_path

__all__ = ["file_sha256", "PipelineStore", "text_sha256", "versioned_path", "VERSION_SUFFIX"]
