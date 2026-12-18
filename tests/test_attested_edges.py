"""The attested-edges eval (user: make sure edges don't get lost again).

The family tree can only place people who have family edges — a person
whose *text* attests a family link ("married X", "X's son") but whose
relationships lack the edge is stranded in "Also in the archive". Ernie,
Walter and Quentin were exactly that. This eval scans the live archive's
relation/bio text for attested spouse/parent/inlaw links and refuses the
build if any lacks the corresponding edge — a text claim with no edge is
a lost edge, wherever it happens.

The scanner is `tools.attestation.attested_edge_gaps` — one pattern set and
one resolver, shared with the archive eval, never a second copy here.

Same-name people are resolved leniently: the edge exists if ANY person
with that name is linked. Unresolvable names (no cast match) are skipped —
the eval checks what the archive can name, never invents.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from loft.archive.attestation import attested_edge_gaps
from loft.records.loft_paths import LoftPaths
from loft.records.records import Person, Relationship


def _latest(paths: list[Path]) -> Path:
    best: tuple[int, Path] | None = None
    for p in paths:
        m = re.search(r"(\d+)\.json$", p.name)
        version = int(m.group(1)) if m else 1
        if best is None or version > best[0]:
            best = (version, p)
    assert best is not None
    return best[1]


@pytest.mark.archive
@pytest.mark.skipif(not list(LoftPaths.ARCHIVE_DIR.glob("people*.json")), reason="archive not bootstrapped yet")
def test_attested_family_links_have_edges() -> None:
    paths = sorted((LoftPaths.ARCHIVE_DIR).glob("people*.json"))
    table: dict[str, Any] = json.loads(_latest(paths).read_text(encoding="utf-8"))
    people = [Person.from_dict(person) for person in table.get("people", [])]
    relationships = [Relationship.from_dict(edge) for edge in table.get("relationships", [])]
    offenders = attested_edge_gaps(people, relationships)
    assert not offenders, "text-attested family links with no edge — the tree cannot place them:\n" + "\n".join(
        offenders
    )
