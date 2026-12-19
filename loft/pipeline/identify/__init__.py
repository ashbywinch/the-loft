"""The identification pass (stage 7): an agreed document's text read for the
people and places it names.

The pass is the machine's reading, proposed for the stage-8 review (UR1 7→8):
the model names the entities, and this module resolves each name against the
standing knowledge — a known person or place is linked to its record, an
unknown one becomes a proposed record carrying the document's own words. The
model never asserts a relationship or a fact: the review asks the family.

The pass's answer becomes the review's queue (`document_claims`): one claim
per proposed mention, the document's surfacing sentence as its evidence.
"""

from __future__ import annotations

from loft.pipeline.identify.document_claims import DocumentClaims, document_claims
from loft.pipeline.identify.document_records import DocumentRecords
from loft.pipeline.identify.identification_error import IdentificationError
from loft.pipeline.identify.identifier import Identifier
from loft.pipeline.identify.identify import identify
from loft.pipeline.identify.surfacing import surfacing_quote

__all__ = [
    "DocumentClaims",
    "DocumentRecords",
    "IdentificationError",
    "Identifier",
    "document_claims",
    "identify",
    "surfacing_quote",
]
