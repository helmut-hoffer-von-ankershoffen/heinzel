"""Keep a moved module's historical home: serialization identity and one namespace with a resident generation."""

import sys
from typing import Any


def publish(namespace: dict[str, Any], published: str) -> None:
    """Give the module's own classes and functions their historical `__module__`; adopt a complete resident module.

    A process that loaded the historical module before a wheel swap keeps it; a fresh service module executed later
    then serves that resident namespace, so patches and class identities stay one. A facade that is still importing
    this module is partial and is never adopted.
    """
    name = namespace["__name__"]
    contract = {key for key, value in tuple(namespace.items()) if getattr(value, "__module__", None) == name}
    for value in tuple(namespace.values()):
        if getattr(value, "__module__", None) == name:
            value.__module__ = published
    resident = sys.modules.get(published)
    if (
        resident is not None
        and not getattr(getattr(resident, "__spec__", None), "_initializing", False)
        and contract <= vars(resident).keys()
    ):
        sys.modules[name] = resident
