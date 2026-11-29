"""Disposition."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.identity_map.constants import Basis


@dataclass(frozen=True)
class Disposition:
    """An identity record's new disposition and the basis it rests on."""

    decision: str
    basis: Basis
