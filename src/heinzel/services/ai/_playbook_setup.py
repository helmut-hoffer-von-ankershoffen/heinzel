"""The playbook setup service contract (ADR 0032, 0037): what the module that owns contracts implements.

`heinzel.kernel.ai._playbooks` stays the published path: `PlaybookSetup` keeps it as its `__module__`, and a process
that holds the class there keeps its own after a wheel swap.
"""

import sys
from typing import cast

from heinzel.services.core._config import ConfigEditor
from heinzel.services.core._prompter import Prompter
from heinzel.spec._playbook_declarations import PlaybookLet

_PUBLISHED_MODULE = "heinzel.kernel.ai._playbooks"


def _published[T](contract: type[T]) -> type[T]:
    """Keep a resident class authoritative: a process holding the published path keeps one identity."""
    contract.__module__ = _PUBLISHED_MODULE
    for path in (_PUBLISHED_MODULE, "heinzel.kernel._playbooks"):
        resident = sys.modules.get(path)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
    return contract


@_published
class PlaybookSetup:
    """Runs a playbook's setup step: a service of the module that owns contracts (the built-in `workflow`).

    `Module.playbook` declares a setup step (ADR 0032) for its module that asks for this service by type, so
    `hz setup <module>` and `hz setup` walk through the playbook only when such a module is enabled.
    """

    def run(self, playbook: PlaybookLet, prompter: Prompter, editor: ConfigEditor) -> None:
        """Propose the playbook's settings, the assets its hints find and its templates; apply what is accepted.

        Raises:
            NotImplementedError: Always; the providing module implements it.
        """
        raise NotImplementedError


__all__ = ["PlaybookSetup"]
