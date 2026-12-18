"""The architecture layers (user): the review API subset over the store is
a layer boundary, and this pins the whole stack's direction.

Layers: app (frontend) -> server (HTTP) -> archive (the domain API over the
store) -> store (the append-only persistence seam). The pipeline tools must
also route their data through the store or archive. The rules:
- the HTTP layer reaches the data ONLY through the Archive's methods —
  never the store's file methods, never an ad-hoc identity-table write;
- the review flow's operations (resolve/decide, the session records) are
  Archive methods, not handler-level edits;
- the read-only derived layers (projection, memory) never write the
  identity tables;
- the domain imports the store, never the HTTP layer;
- the pipeline layer (layout, registry, adopt, classify, sync) routes all
  data persistence through the store or archive — never direct edits.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOFT = ROOT / "loft"


def _paths(name: str) -> list[Path]:
    """The file(s) a loft module name resolves to, wherever they live."""
    matches = sorted(path for path in LOFT.rglob(name) if path.is_file())
    if matches:
        return matches
    return sorted(path for path in LOFT.rglob(f"{name}.py") if path.is_file())


def _imports_path(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _source(name: str) -> str:
    """A module's text — every file of it, for a package."""
    return "\n".join(path.read_text(encoding="utf-8") for path in _paths(name))


def _imports(name: str) -> set[str]:
    """The dotted modules a module imports, read from its AST."""
    modules: set[str] = set()
    for path in _paths(name):
        modules |= _imports_path(path)
    return modules


def test_the_http_layer_routes_data_through_the_archive_api() -> None:
    server = _source("server.py")
    for call in (
        "archive.resolve_person(",
        "archive.review_queue()",
        "archive.record_review_message(",
        "archive.record_review_decision(",
        "archive.get_identity(",
    ):
        assert call in server, f"the server must route through the Archive API: {call}"
    assert "save_identity(" not in server, "the HTTP layer never writes an identity table"
    for forbidden in ("store.read(", "store.write_new(", "store.read_bytes(", "store.delete(", "store.exists("):
        assert forbidden not in server, f"the HTTP layer never touches the store's files: {forbidden}"


def test_the_read_only_derived_layers_never_write_the_identity_tables() -> None:
    for name in ("projection.py", "memory.py"):
        assert "save_identity(" not in _source(name), f"{name} must not write the identity tables"


def test_the_archive_is_the_domain_api_over_the_store() -> None:
    archive = _source("archive.py")
    assert "loft.live.file_store" in _imports("archive.py")
    assert "save_identity" in archive
    assert not any(module == "fastapi" or module.startswith("fastapi.") for module in _imports("archive.py"))


def test_the_pipeline_layer_routes_data_through_the_store() -> None:
    """Every tool that persists pipeline artifacts (layouts, guess text,
    orientation reports, registry records) routes through the store or
    archive API."""
    pipeline_tools = (
        "chain.py",
        "layout.py",
        "layout_apply_selfreport.py",
        "sync.py",
        "adopt.py",
        "classify.py",
    )
    for name in pipeline_tools:
        assert _imports(name) & {"loft.live.file_store", "loft.live.pipeline_store", "loft.archive.archive"}, (
            f"{name} must import from the store layer (loft.live.file_store or loft.live.pipeline_store) "
            f"to route data persistence through the append-only archive API"
        )
    registry = set().union(*(_imports_path(path) for path in (LOFT / "live" / "registry").glob("*.py")))
    assert "loft.live.pipeline_store" in registry, "the registry must read through the store, not via Path.read_text"


def test_the_stage_layout_is_spelled_in_one_module() -> None:
    """The artefact layout lives in `loft/pipeline/artefacts.py` and nowhere
    else in the live pipeline; the migration importer reads the old work tree
    once and is the only legacy spelling."""
    offenders: list[str] = []
    for folder in ("pipeline", "archive"):
        for path in (LOFT / folder).rglob("*.py"):
            if path.name in ("artefacts.py", "import_pipeline.py") or "test" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for spelling in (
                '"ocr-guess"',
                "'ocr-guess'",
                '"oriented"',
                "'oriented'",
                '"boundaries.json"',
                "'boundaries.json'",
            ):
                if spelling in text:
                    offenders.append(f"{path.relative_to(ROOT)}: {spelling}")
    assert offenders == [], f"the stage layout is spelled outside loft/pipeline/artefacts.py: {offenders}"
