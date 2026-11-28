"""Implementation-free service contracts, recognizable even when no provider is installed."""

import sys
from typing import cast


def published_contract[T](contract: type[T]) -> type[T]:
    """Reuse a resident class at its published module path before building dependent contracts."""
    resident = sys.modules.get(contract.__module__)
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))


@published_contract
class ServiceContract:
    """Base for a required injected interface declared in the SDK or a neutral contract package.

    A provider registers an implementation with ``module.service(Contract, Implementation)``. Consumers annotate
    parameters with the contract. Missing providers make only dependent operations unavailable, including through
    service factories; the interface never becomes a CLI argument, MCP input or API request parameter.
    """

    __module__ = "heinzel.kernel._services"
