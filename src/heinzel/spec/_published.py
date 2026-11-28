"""Preserve historical provider identities across wheel replacement (ADR 0028)."""

import sys
from typing import cast


def published_provider[T](contract: type[T]) -> type[T]:
    """Keep a resident contract authoritative before its dependent models are built."""
    contract.__module__ = "heinzel.kernel._protocols"
    resident = sys.modules.get(contract.__module__)
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))
