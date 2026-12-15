"""The architecture layers — enforced, not hoped (the repo self-check, §3b).

Layer patterns are ABSOLUTE, derived from the repo root at runtime —
relative or ./-anchored globs match nothing against absolute paths and make
the check pass vacuously (skill://archunitpython-glob-rules).

The layers are TECHSPEC §19.1's: **domain** → **persistence** → **surfaces**,
with **evals** outside them. A transfer is the target architecture; until the
`loft/` package move (REWRITE-PLAN E1), the domain's records live where they
were written — `document/`, and the record/vocabulary and pure path modules in
`pipeline/` and `tools/`. The domain list below is that interim home, and the
rule is already the target's: a domain module never imports persistence or a
surface. The E1 move relocates files; it does not change the layers.

- **domain** — the records, their vocabularies, and the pure file/path helpers
  they use: `document/`; the page/row/reading records, the registry and file
  store, the classification and boundary vocabularies; `tools/records`,
  `tools/ref`, the date/basis records, and the atomic path helpers.
- **persistence** — `loft/live/`'s store, projections, collections, content,
  tables and errors. It may depend only on the domain.
- **surfaces** — the pipeline stages, the server, the CLI, the archive facade
  and the compatibility exporters (which live under `loft/live/` until E1 moves
  them to `loft/archive/`). They may depend on persistence and domain.
- **evals** — the standalone evaluation harnesses; nothing outside them may
  import one.

Every production module under `document/`, `pipeline/`, `tools/`, `loft/` and
`scripts/` must belong to exactly one layer; a new file defaults to
**surfaces**, so a new domain record has to be declared here deliberately.
`tests/` and `research/` are outside the production layers.
"""

import re
from itertools import combinations
from pathlib import Path

from archunitpython import assert_passes, project_layers

ROOT = str(Path(__file__).resolve().parents[1])
R = Path(ROOT)

# The domain's interim home: record/vocabulary modules and the pure helpers
# they depend on. A module joins this list by what it *is*, never to silence a
# violation — persistence or a surface importing it is the thing that changes.
DOMAIN_MODULES = (
    "loft/__init__.py",
    "pipeline/adoption_result.py",
    "pipeline/artefacts.py",
    "pipeline/batch_record.py",
    "pipeline/boundary.py",
    "pipeline/classified_pages.py",
    "pipeline/confirmation.py",
    "pipeline/detect/column_run.py",
    "pipeline/detect/mark.py",
    "pipeline/detect/row_band.py",
    "pipeline/page_classification.py",
    "pipeline/page_flag.py",
    "pipeline/page_text.py",
    "pipeline/path_suffix.py",
    "pipeline/pile_candidate.py",
    "pipeline/registry_entry.py",
    "pipeline/rows/drawn_word.py",
    "pipeline/rows/page_visuals.py",
    "pipeline/rows/row_runs.py",
    "pipeline/rows/rows.py",
    "pipeline/rows_reading.py",
    "tools/asset.py",
    "tools/atomic.py",
    "tools/date_mention.py",
    "tools/dated_fact.py",
    "tools/decision_basis.py",
    "tools/fold.py",
    "tools/gone_person.py",
    "tools/gone_place.py",
    "tools/item_search.py",
    "tools/loft_paths.py",
    "tools/record_statuses.py",
    "tools/records.py",
    "tools/ref.py",
    "tools/search_documents.py",
    "tools/split_item.py",
    "tools/theme.py",
)
DOMAIN_DIRS = ("document", "pipeline/registry", "pipeline/rows/render", "pipeline/store", "tools/store")

# The live package's surface modules: the compatibility exporters, the importers
# and the operational commands. They are surfaces that have not moved to
# `loft/archive/` yet; the rest of `loft/live/` is persistence.
LIVE_SURFACE = {
    "compat",
    "compat_documents.py",
    "compat_items.py",
    "compat_pages",
    "compat_proposed.py",
    "compat_reviews.py",
    "export",
    "import_identity.py",
    "import_items.py",
    "import_pipeline.py",
    "import_reviews.py",
    "migrate",
    "operational",
    "stage_writes.py",
    "verify",
}

EVAL_FILES = ("tools/affected_evals.py", "tools/eval_memory.py")
# The production roots the layers cover, and the ones outside them by design:
# the test suites and the research experiments are not production code.
ROOTS = ("document", "pipeline", "tools", "loft", "scripts")


def _is_live_surface(path: Path) -> bool:
    """Whether a file under `loft/live/` is one of the archive/ops surfaces."""
    head = path.relative_to(R / "loft" / "live").parts[0]
    return head in LIVE_SURFACE or head.removesuffix(".py") in LIVE_SURFACE


def _members() -> tuple[set[Path], set[Path], set[Path], set[Path]]:
    """Every production module, grouped by the layer that owns it."""
    domain: set[Path] = set()
    for name in DOMAIN_MODULES:
        path = R / name
        if path.is_file():
            domain.add(path)
    for folder in DOMAIN_DIRS:
        domain.update((R / folder).rglob("*.py"))
    evals = {R / name for name in EVAL_FILES} | set((R / "pipeline" / "evals").rglob("*.py"))
    live = set((R / "loft" / "live").rglob("*.py"))
    persistence = {p for p in live if not _is_live_surface(p)}
    surfaces: set[Path] = set()
    for base in (R / "pipeline", R / "tools", R / "scripts"):
        for path in base.rglob("*.py"):
            if path in domain or path in evals:
                continue
            surfaces.add(path)
    surfaces |= {p for p in live if _is_live_surface(p)}
    return domain, persistence, surfaces, evals


def _layers(domain: set[Path], persistence: set[Path], surfaces: set[Path], evals: set[Path]):
    la = project_layers(ROOT)
    # `fnmatch`'s `*` crosses "/", so one absolute folder pattern is the whole
    # subtree (skill://archunitpython-glob-rules). Only a mixed package needs
    # its files named one by one.
    la = la.layer("evals").defined_by(f"{ROOT}/pipeline/evals/*.py")
    for folder in DOMAIN_DIRS:
        la = la.layer("domain").defined_by(f"{R / folder}/*.py")
    folder_files = {p for folder in DOMAIN_DIRS for p in (R / folder).rglob("*.py")}
    eval_folder = set((R / "pipeline" / "evals").rglob("*.py"))
    for name, files, covered in (
        ("domain", domain, folder_files),
        ("evals", evals, eval_folder),
        ("persistence", persistence, set()),
        ("surfaces", surfaces, set()),
    ):
        for path in sorted(files - covered):
            la = la.layer(name).defined_by(str(path))
    la = la.where_layer("domain").may_not_depend_on_layers("persistence", "surfaces")
    la = la.where_layer("persistence").may_only_depend_on_layers("domain")
    la = la.where_layer("surfaces").may_not_depend_on_layers("evals")
    return la


def test_every_production_module_belongs_to_one_layer() -> None:
    """No module escapes the layer rules, and none is claimed by two layers."""
    domain, persistence, surfaces, evals = _members()
    production = {path for base in ROOTS for path in (R / base).rglob("*.py")}
    layers = {
        "domain": domain,
        "persistence": persistence,
        "surfaces": surfaces,
        "evals": evals,
    }
    missing = sorted(str(path.relative_to(R)) for path in production - set().union(*layers.values()))
    assert not missing, f"production modules in no layer: {missing}"
    for name, other in combinations(layers, 2):
        shared = sorted(str(path.relative_to(R)) for path in layers[name] & layers[other])
        assert not shared, f"modules in both {name} and {other}: {shared}"


def test_the_layers_depend_only_downward() -> None:
    """Domain never reaches persistence or a surface; persistence reaches only
    the domain; no surface imports an eval harness."""
    domain, persistence, surfaces, evals = _members()
    assert_passes(_layers(domain, persistence, surfaces, evals))


def test_sqlite3_is_confined_to_loft_live() -> None:
    """`loft/live/` is the one package that speaks SQL (TECHSPEC §19.2).

    The SQL-only tests are the deliberate exception; no production module
    outside the live package imports sqlite3.
    """
    root = Path(ROOT)
    allowed = root / "loft" / "live"
    offenders: list[str] = []
    for package in ("loft", "tools", "pipeline", "document", "scripts", "research"):
        for path in (root / package).rglob("*.py"):
            if allowed in path.parents:
                continue
            text = path.read_text(encoding="utf-8")
            if re.search(r"^\s*(?:import sqlite3\b|from sqlite3\b)", text, re.MULTILINE):
                offenders.append(str(path.relative_to(root)))
    assert offenders == [], f"sqlite3 is legal only under loft/live/: {offenders}"
    assert (allowed / "database.py").is_file(), "the live database package must exist"
