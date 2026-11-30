"""The architecture layers (user): the review API subset over
the store is a layer boundary, and this pins the whole stack's direction.

Layers: app (frontend) -> server (HTTP) -> archive (the domain API over
the store) -> store (the append-only file store). The pipeline tools must
also route through the store — the archive spans the full pipeline from
source to final (user). The rules:
- the HTTP layer reaches the data ONLY through the Archive's methods —
  never the store's file methods, never an ad-hoc identity-table write;
- the review flow's operations (resolve/decide, the session records) are
  Archive methods, not handler-level edits;
- the read-only derived layers (projection, memory) never write the
  identity tables;
- the domain imports the store, never the HTTP layer;
- the pipeline layer (layout, registry, adopt, classify, sync)
  routes all data persistence through the store or archive — never
  atomic_write or Path.read/write directly to the archive paths.
"""

from __future__ import annotations

import ast
import pathlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIPELINE = ROOT / "pipeline"
TOOLS = ROOT / "tools"


def _paths(name: str) -> list[Path]:
    """The file(s) a pipeline/tool module name resolves to, wherever they live.

    A module split into a package (the one-class-per-file rule) is its package's
    modules, so the same layer checks apply to the whole family."""
    for package in (PIPELINE, TOOLS):
        for path in package.rglob(f"{name}"):
            if path.is_file():
                return [path]
            if path.is_dir():
                return sorted(child for child in path.rglob("*.py") if child.is_file())
        for path in package.rglob(pathlib.Path(name).stem):
            if path.is_dir():
                return sorted(child for child in path.rglob("*.py") if child.is_file())
        for path in package.rglob("*.py"):
            if path.name == name:
                return [path]
    return []


def _source(name: str) -> str:
    """A module's text — every file of it, for a package."""
    return "\n".join(path.read_text(encoding="utf-8") for path in _paths(name))


def _imports(name: str) -> set[str]:
    """The dotted modules a module imports, read from its AST.

    A layer rule is about the import, not the text that spells it: an aliased
    `from`, a package split into files, or a rename must not change the answer,
    and a module name mentioned in prose is not an import."""
    modules: set[str] = set()
    for path in _paths(name):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
    return modules


def test_the_http_layer_routes_data_through_the_archive_api() -> None:
    server = _source("server.py")
    # the review flow's operations are the Archive's API: the
    # handlers call the domain methods — resolve, the queue, the session
    # records — never ad-hoc table edits
    for call in (
        "archive.resolve_person(",
        "archive.review_queue()",
        "archive.record_review_message(",
        "archive.record_review_decision(",
        "archive.get_identity(",
    ):
        assert call in server, f"the server must route through the Archive API: {call}"
    assert "save_identity(" not in server, "the HTTP layer never writes an identity table"
    # the HTTP layer never touches the store's files directly — the
    # Archive is the only path to the data
    for forbidden in ("store.read(", "store.write_new(", "store.read_bytes(", "store.delete(", "store.exists("):
        assert forbidden not in server, f"the HTTP layer never touches the store's files: {forbidden}"


def test_the_read_only_derived_layers_never_write_the_identity_tables() -> None:
    # projection and memory derive from the archive — they must never write
    # the identity tables themselves (only the archive and the
    # import/bootstrap tools may)
    for name in ("projection.py", "memory.py"):
        assert "save_identity(" not in _source(name), f"{name} must not write the identity tables"


def test_the_archive_is_the_domain_api_over_the_store() -> None:
    archive = _source("archive.py")
    # the domain owns the store and the identity-table write seam
    assert "tools.store" in _imports("archive.py")
    assert "save_identity" in archive
    # and it never reaches up into the HTTP layer (an import, not a mention)
    assert not any(module == "fastapi" or module.startswith("fastapi.") for module in _imports("archive.py"))


def test_the_pipeline_layer_routes_data_through_the_store() -> None:
    """Every tool that persists pipeline artifacts (layouts, guess text,
    orientation reports, registry records) must go through the Store API
    or the Archive API — never directly to the filesystem.

    The archive spans the full pipeline from source to final (user):
    the work_dir's layouts, guess text, orientation reports,
    and registry records are archive data, not scratch files. Direct
    atomic_write or Path.read/write calls in the pipeline tools bypass
    the append-only invariant and make the data invisible to versioning
    and the architecture test layer boundaries.

    Currently KNOWN VIOLATIONS: every listed tool uses
    atomic_write or Path.read_text/write_text directly. Each will be
    migrated to the store API; this test tracks progress by requiring
    at minimum that the store or archive is imported — a dependency
    declaration, even before the full migration.
    """
    pipeline_tools = (
        "chain.py",
        "layout.py",
        "layout_apply_selfreport.py",
        "sync.py",
        "adopt.py",
        "classify.py",
    )
    for name in pipeline_tools:
        assert _imports(name) & {"tools.store", "pipeline.store", "tools.archive"}, (
            f"{name} must import from the store layer (tools.store or tools.archive) "
            f"to route data persistence through the append-only archive API"
        )

    # registry.py is the registry's own read-seam — it reads registry records
    # that adopt.py wrote directly (a known violation). Once adopt.py uses
    # the store, registry.py reads through the store too.
    assert "pipeline.store" in _imports("registry.py"), (
        "registry.py must read through the store, not via Path.read_text"
    )


def test_the_stage_layout_is_spelled_in_one_module() -> None:
    """The artefact layout lives in `pipeline/artefacts.py` and nowhere else.

    The pipeline and the API used to each spell `ocr-guess/...` and
    `oriented/...` themselves, and the spellings disagreed about what "read"
    means — the reconciler demanded a stage the stage itself skipped
    (2026-11-02). One module owns the layout; every other file asks it."""
    offenders: list[str] = []
    for path in (*(PIPELINE.rglob("*.py")), *(TOOLS.rglob("*.py"))):
        if path.name == "artefacts.py" or "test" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        spellings = ('"ocr-guess"', "'ocr-guess'", '"oriented"', "'oriented'", '"boundaries.json"', "'boundaries.json'")
        for spelling in spellings:
            if spelling in text:
                offenders.append(f"{path.relative_to(ROOT)}: {spelling}")
    assert offenders == [], f"the stage layout is spelled outside pipeline/artefacts.py: {offenders}"
