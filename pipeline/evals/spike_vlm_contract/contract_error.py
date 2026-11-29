"""ContractError."""

from __future__ import annotations


class ContractError(ValueError):
    """The VLM's answer violates the schema — fail loudly, never merge."""
