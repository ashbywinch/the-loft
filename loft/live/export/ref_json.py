"""RefBasis and RefJson."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RefBasis:
    """A reference's basis: the knowledge/recollection pair and the evidence
    the record carries beside it."""

    basis: str
    confidence: str
    text: str = ""
    by: str = ""
    when: str = ""

    def to_dict(self) -> dict[str, str]:
        data = {"basis": self.basis, "confidence": self.confidence}
        for key in ("text", "by", "when"):
            value = getattr(self, key)
            if value:
                data[f"basis_{key}"] = value
        return data


@dataclass(frozen=True)
class RefJson:
    """One item reference in the human archive: the id, its confirmation and
    the label the kind carries (a person/place/org's name, a theme/item's
    title), with the basis when it has one."""

    id: str
    status: str
    label: str
    label_key: str = "name"
    basis: RefBasis | None = None

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {"id": self.id, "status": self.status}
        data[self.label_key] = self.label
        if self.basis is not None:
            data.update(self.basis.to_dict())
        return data
