"""The connector a built-in module's own setting names, in place of the one `[capabilities]` binds (ADR 0141).

A suggestion about Heinzel goes to the tracker in `suggest.tracker`, never to the one the person's work is in. So the
settings of a built-in module may name its connector for a capability (`ModuleSettings.own_adapters`). It then serves
all the module declared for that capability. While the setting is empty nothing serves it: the bound connector never
steps in. A plugin can't do this: it would write into a connector the person did not bind for it.
"""

import logging
from collections.abc import Callable, Iterable, MutableMapping
from dataclasses import dataclass

from pydantic import ValidationError

from heinzel.services.core._logging import log_event
from heinzel.spec._capability_types import CAPABILITIES, NO_ADAPTER, Mode, Requirement
from heinzel.spec._config import ModuleSettings
from heinzel.spec._errors import HeinzelError

logger = logging.getLogger("heinzel.kernel._kernel")  # the kernel's events, under the kernel's logger

NAME = "NAME"
"""Stands in a command for the connector to choose while there are several."""


@dataclass(frozen=True, slots=True)
class OwnAdapter:
    """The setting of one built-in module that names its connector for one capability."""

    module: str
    capability: str
    field: str
    model: type[ModuleSettings]
    read: Callable[[type[ModuleSettings]], ModuleSettings]
    """The settings in effect, read on every question: a changed setting counts without a restart."""

    @property
    def setting(self) -> str:
        """The setting by its full name, e.g. `suggest.tracker`."""
        return f"{self.module}.{self.field}"

    @property
    def kind(self) -> str:
        """What is chosen, in a sentence, e.g. `tracker`."""
        return (CAPABILITIES[self.capability].title or self.capability).lower()

    def name(self) -> str | None:
        """The connector it names, installed or not; None while it names none or can't be read."""
        try:
            value: object = getattr(self.read(self.model), self.field)
        except (HeinzelError, ValidationError):  # doctor names the wrong value; until then nobody serves the module
            return None
        return value if isinstance(value, str) and value not in {"", NO_ADAPTER} else None

    def pin(self, requirement: Requirement) -> Requirement:
        """`requirement` for this connector alone; for none at all while the setting names none."""
        return Requirement(requirement.capability, requirement.modes, self.name() or NO_ADAPTER)

    def problem(self, name: str | None, providers: int, missing: frozenset[Mode]) -> str:
        """Why the connector `name`, which `providers` modules provide, can't be used; it lacks the modes `missing`."""
        if name is None:
            return f"no {self.kind} is chosen for {self.model.section_title or self.module}"
        if providers != 1:
            why = "is not installed" if not providers else f"{providers} plugins provide under this name"
        else:
            why = "can only be read" if "write" in missing else "can't be read"
        return f"`{self.setting}` names {name}, which {why}"

    def command(self, names: Iterable[str]) -> str:
        """The command line that chooses one of `names`, or finds a plugin while there is none."""
        found = list(names)
        if not found:
            return f"hz system plugin search --text {self.capability}"
        return f"hz system config set {self.setting} {found[0] if len(found) == 1 else NAME}"

    def fix(self, names: Iterable[str]) -> str:
        """What to do, as the end of a sentence: which of `names` to choose, and the command line that does it."""
        found = list(names)
        if not found:
            return f"no installed {self.kind} fits, so find a plugin with `{self.command(found)}`"
        listed = " or ".join(filter(None, [", ".join(found[:-1]), found[-1]]))
        return f"choose {listed} with `{self.command(found)}`"


def own_adapters(
    declared: Iterable[tuple[str, bool, type[ModuleSettings]]],
    read: Callable[[type[ModuleSettings]], ModuleSettings],
    errors: MutableMapping[str, str],
) -> list[OwnAdapter]:
    """The connectors named by the settings `declared`: each a module's name, whether it is built in, and its class.

    A plugin's are left out and reported in `errors`: what it needs is served by the binding, as before.
    """
    found: list[OwnAdapter] = []
    for module, builtin, model in declared:
        for capability, field in model.own_adapters.items():
            if builtin:
                found.append(OwnAdapter(module, capability, field, model, read))
                continue
            problem = f"only a built-in module may choose a connector of its own for {capability}"
            log_event(logger, "kernel.requirement.skipped", level=logging.WARNING, qualname=module, problem=problem)
            errors[module] = f"Setting skipped: {problem}"
    return found
