"""The identity collections beyond people — places, orgs, themes, relationships.

TECHSPEC/08 §19.4: one repository per collection on `Change`, one reader on
the store; each owns its record's row mapping. The four kinds share the
version/event/upsert mechanics, so one `Collection` class takes a `Kind`
description (its table, columns, record mapping and child rows); the record
types stay typed.

One file per collection, named after its entity: `place.py`, `org.py`,
`theme.py`, `relationship.py`. `kind.py` holds the description and the rules
every kind needs (the record's id, the JSON-column wire, what a delete
removes); `collection.py` holds the read half and the write half; `merge.py`
holds the merge verb and its payload, shared with the person collection.
"""

from loft.live.identity.child_rows import ChildRows
from loft.live.identity.collection import Collection
from loft.live.identity.json_column import json_column
from loft.live.identity.kind import Kind
from loft.live.identity.org import ORG
from loft.live.identity.place import PLACE
from loft.live.identity.relationship import RELATIONSHIP, relationship_id
from loft.live.identity.theme import THEME

__all__ = [
    "ORG",
    "PLACE",
    "RELATIONSHIP",
    "THEME",
    "ChildRows",
    "Collection",
    "Kind",
    "json_column",
    "relationship_id",
]
