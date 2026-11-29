"""RegistryError."""

from __future__ import annotations


class RegistryError(RuntimeError):
    """A registry or batch operation failed; the message is the plain-language line."""
