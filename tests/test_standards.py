"""Mechanical standards checks (docs/coding-standards.md,
docs/testing-standards.md): rules that are stated as house convention and
are cheaply verifiable in code. The shape/behaviour rules (fail-fast
patterns, UX conventions, no backward-compat shims) stay with the LLM
reviewer — the reviewer is the right tool for judgement, these for fact."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# third-party modules kept out of this repo's module contract; ruff and
# pyrefly exclude the same set
VENDORED: set[str] = set()

# generated or external trees: the house rules do not apply to them
SKIP_DIRS = {".venv", ".git", "node_modules", "lucidlint-dist", "dist", "archive", "__pycache__"}


def test_every_loft_module_has_a_docstring() -> None:
    """docs/coding-standards.md: every public module gets a docstring
    stating its contract — a module that can't say what it does is a
    candidate for deletion, not a comment."""

    missing = [
        str(path.relative_to(REPO))
        for path in sorted((REPO / "loft").rglob("*.py"))
        if path.name not in VENDORED and not path.read_text(encoding="utf-8").lstrip().startswith(('"""', "'''"))
    ]
    assert not missing, f"loft modules missing a docstring: {missing}"


def test_no_runtime_dependencies() -> None:
    """docs/TECHSPEC.md §2 / coding-standards.md: no framework, no build
    step, no runtime npm deps — the app ships as files. A "dependencies"
    entry in package.json is a decision point, never a silent addition."""

    package = json.loads((REPO / "package.json").read_text(encoding="utf-8"))
    assert "dependencies" not in package, "runtime dependencies are a standards change — discuss first"


def _own_modules(root: Path = REPO) -> list[Path]:
    """The repo's own Python files — every tree a house rule applies to.

    A nested checkout (a harness worktree, a vendored repo) is its own tree:
    the walk stops at its root instead of policing another repository's files.
    A worktree marks the root with a `.git` file, a clone with a `.git`
    directory, so both are recognised."""
    own: list[Path] = []
    for directory, subdirs, files in os.walk(root):
        here = Path(directory)
        subdirs[:] = sorted(name for name in subdirs if name not in SKIP_DIRS and not (here / name / ".git").exists())
        own.extend(here / name for name in files if name.endswith(".py"))
    return sorted(own)


def test_no_docstring_is_displaced_by_a_statement() -> None:
    """A string statement after the first statement of a module, class or
    function is not a docstring: Python discards it, so the contract is
    visible in the source and `__doc__` is `None`. Ten classes had one
    (2026-11-29) — a constant added above the docstring displaces it. The
    fix is to move the string to the head, never to delete the words."""
    displaced: list[str] = []
    for path in _own_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for statement in node.body[1:]:
                if (
                    isinstance(statement, ast.Expr)
                    and isinstance(statement.value, ast.Constant)
                    and isinstance(statement.value.value, str)
                ):
                    displaced.append(f"{path.relative_to(REPO)}:{statement.lineno}")
    assert not displaced, f"a docstring displaced by a statement — move it to the head: {displaced}"


def test_a_nested_checkout_is_not_this_repos_tree(tmp_path: Path) -> None:
    """A harness worktree under the repo is its own tree: a rule broken inside
    another checkout must not fail this repo's gate (a `.kilo/worktrees` copy
    of the repo did exactly that). A worktree marks its root with a `.git`
    file, which is what the walk recognises."""
    (tmp_path / "own.py").write_text('"""This repo\'s module."""\n', encoding="utf-8")
    nested = tmp_path / "vendor" / "copy"
    (nested / "pkg").mkdir(parents=True)
    (nested / ".git").write_text("gitdir: /elsewhere/.git/worktrees/copy\n", encoding="utf-8")
    (nested / "pkg" / "bad.py").write_text("x = 1\n'displaced'\n", encoding="utf-8")

    assert _own_modules(tmp_path) == [tmp_path / "own.py"]
