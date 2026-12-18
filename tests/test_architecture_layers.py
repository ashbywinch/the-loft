"""The architecture layers — enforced, not hoped (the repo self-check, §3b).

Layer patterns are ABSOLUTE, derived from the repo root at runtime —
relative or ./-anchored globs match nothing against absolute paths and make
the check pass vacuously (skill://archunitpython-glob-rules).

The layers are TECHSPEC §19.1's **domain** → **persistence** → **surfaces**,
with **evals** outside them, now in their target `loft/` packages:

- **domain** — `loft/records`, `loft/document`, `loft/review`: the records,
  their vocabularies, the page/row/document model and the review's claims.
  They never depend on persistence or a surface.
- **persistence** — `loft/live/`: the store, projections, collections,
  content, tables, SQLite and errors. It may depend only on the domain.
- **surfaces** — `loft/app`, `loft/cli`, `loft/pipeline`, `loft/archive` and
  the repo's scripts. They may depend on persistence and domain.
- **evals** — `loft/evals/`: the standalone evaluation harnesses; nothing
  outside them may import one.

Every production module under `loft/` and `scripts/` must belong to exactly
one layer; `tests/` and `research/` are outside the production layers.
"""

import re
from itertools import combinations
from pathlib import Path

from archunitpython import assert_passes, project_layers

ROOT = str(Path(__file__).resolve().parents[1])
R = Path(ROOT)

DOMAIN_DIRS = ("loft/records", "loft/document", "loft/review")
PERSISTENCE_DIRS = ("loft/live",)
SURFACE_DIRS = ("loft/app", "loft/cli", "loft/pipeline", "loft/archive")
EVAL_DIRS = ("loft/evals",)
SURFACE_FILES = ("loft/__init__.py",)


def _python_files(folder: str) -> set[Path]:
    base = R / folder
    return {path for path in base.rglob("*.py")} if base.is_dir() else set()


def _members() -> tuple[set[Path], set[Path], set[Path], set[Path]]:
    """Every production module, grouped by the layer that owns it."""
    domain = set().union(*(_python_files(folder) for folder in DOMAIN_DIRS))
    persistence = set().union(*(_python_files(folder) for folder in PERSISTENCE_DIRS))
    evals = set().union(*(_python_files(folder) for folder in EVAL_DIRS))
    surfaces = set().union(*(_python_files(folder) for folder in SURFACE_DIRS))
    surfaces |= {R / name for name in SURFACE_FILES if (R / name).is_file()}
    surfaces |= {path for path in (R / "scripts").rglob("*.py")} if (R / "scripts").is_dir() else set()
    return domain, persistence, surfaces, evals


def _layers(domain: set[Path], persistence: set[Path], surfaces: set[Path], evals: set[Path]):
    la = project_layers(ROOT)
    # `fnmatch`'s `*` crosses "/", so one absolute folder pattern is the whole
    # subtree (skill://archunitpython-glob-rules). Only a mixed package needs
    # its files named one by one.
    for layer, folders in (
        ("domain", DOMAIN_DIRS),
        ("persistence", PERSISTENCE_DIRS),
        ("surfaces", SURFACE_DIRS),
        ("evals", EVAL_DIRS),
    ):
        for folder in folders:
            la = la.layer(layer).defined_by(f"{R / folder}/*.py")
    for name in SURFACE_FILES:
        path = R / name
        if path.is_file():
            la = la.layer("surfaces").defined_by(str(path))
    for path in sorted((R / "scripts").rglob("*.py")) if (R / "scripts").is_dir() else ():
        la = la.layer("surfaces").defined_by(str(path))
    la = la.where_layer("domain").may_not_depend_on_layers("persistence", "surfaces", "evals")
    la = la.where_layer("persistence").may_only_depend_on_layers("domain")
    la = la.where_layer("surfaces").may_not_depend_on_layers("evals")
    return la


def test_every_production_module_belongs_to_one_layer() -> None:
    """No module escapes the layer rules, and none is claimed by two."""
    domain, persistence, surfaces, evals = _members()
    production = set((R / "loft").rglob("*.py"))
    if (R / "scripts").is_dir():
        production |= set((R / "scripts").rglob("*.py"))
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

    No production module outside the live package imports sqlite3; the tests
    are outside the production layers.
    """
    allowed = R / "loft" / "live"
    offenders: list[str] = []
    for package in ("loft", "scripts", "research"):
        base = R / package
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if allowed in path.parents:
                continue
            text = path.read_text(encoding="utf-8")
            if re.search(r"^\s*(?:import sqlite3\b|from sqlite3\b)", text, re.MULTILINE):
                offenders.append(str(path.relative_to(R)))
    assert offenders == [], f"sqlite3 is legal only under loft/live/: {offenders}"
    assert (allowed / "database.py").is_file(), "the live database package must exist"
