"""The identification pass (stage 7): an agreed document's text read for the
people and places it names.

The pass is the machine's reading, proposed for the stage-8 review (UR1 7→8):
the model names the entities, and this module resolves each name against the
standing knowledge — a known person or place is linked to its record, an
unknown one becomes a proposed record carrying the document's own words. The
model never asserts a relationship or a fact: the review asks the family."""

from __future__ import annotations

from pipeline.identify.entries_of import entries_of
from pipeline.identify.identification_error import IdentificationError
from pipeline.identify.identifier import Identifier
from pipeline.identify.identify import identify
from pipeline.identify.slug_of import slug_of

__all__ = ["entries_of", "IdentificationError", "Identifier", "identify", "slug_of"]
