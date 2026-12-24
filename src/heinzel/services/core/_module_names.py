"""Which module gets a name that two want: Core's before a plugin's, then the first one found.

A plugin's module that gets none is skipped together with its submodules, so nobody meets half a plugin, and nothing
of a plugin ever stands inside a module of Core.
"""

import logging
from collections.abc import Mapping, MutableMapping, Sequence
from typing import Protocol

from heinzel.services.core._logging import log_event
from heinzel.spec._errors import HeinzelError
from heinzel.spec._lets import OperationLet

logger = logging.getLogger(__name__)


class _Module(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def lets(self) -> Sequence[object]: ...


class _Origin(Protocol):
    @property
    def distribution(self) -> str: ...

    @property
    def builtin(self) -> bool: ...


class Record(Protocol):
    """What the kernel's `ModuleRecord` says of a module; a service never imports the kernel."""

    @property
    def qualname(self) -> str: ...

    @property
    def parent(self) -> str | None: ...

    @property
    def module(self) -> _Module: ...

    @property
    def origin(self) -> _Origin: ...


class ModuleNames:
    """Decides for one module after the other, parents first, whether it can be registered under its name."""

    def __init__(self, registered: Mapping[str, Record], errors: MutableMapping[str, str]) -> None:
        """Look for a name among `registered`, which the caller goes on filling; report what is skipped in `errors`."""
        self._registered = registered
        self._errors = errors
        self._skipped: set[tuple[str, str | None]] = set()

    def refuses(self, record: Record) -> bool:
        """Whether `record` is skipped: its name is taken, or it stands below a skipped module of the same plugin.

        A module below a skipped one is part of that one's report. A plugin whose module is named like another gets
        one report under its distribution's name; a submodule named like an operation of its parent is reported itself.

        Raises:
            HeinzelError: If the name of a built-in module is taken, which is a bug.
        """
        plugin = record.origin.distribution
        if (plugin, record.parent) in self._skipped:
            self._skipped.add((plugin, record.qualname))
            return True
        taken = record.qualname in self._registered
        if taken:
            problem = f"another module is already named {record.qualname!r}"
        elif self._is_operation(record):
            problem = f"{record.parent!r} already has an operation named {record.module.name!r}"
        else:
            return False
        if record.origin.builtin:
            msg = f"Built-in module {record.qualname!r} can't be registered: {problem}"
            raise HeinzelError(msg)
        self._skipped.add((plugin, record.qualname))
        log_event(
            logger,
            "kernel.module.skipped",
            level=logging.WARNING,
            qualname=record.qualname,
            distribution=plugin,
            problem=problem,
        )
        if not taken:
            self._errors[record.qualname] = f"Skipped: {problem}"
            return True
        earlier = f"{self._errors[plugin]}. " if plugin in self._errors else ""
        self._errors[plugin] = f"{earlier}Skipped: {problem}; the plugin must rename its module"
        return True

    def _is_operation(self, record: Record) -> bool:
        parent = self._registered.get(record.parent) if record.parent else None
        return parent is not None and any(
            isinstance(let, OperationLet) and let.name == record.module.name for let in parent.module.lets
        )
