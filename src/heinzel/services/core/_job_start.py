"""What the supervisor tells the child it starts for a job: that the job's plugin may be loaded alone (ADR 0169).

The supervisor has every plugin loaded, so it reads this from what they declare. A job gets no such word, and its run
loads everything as before, unless all of this holds:

- it is declared by Core or by a plugin, has slots, and neither it nor its module requires a capability;
- its plugin loaded without a problem, neither needs another plugin's distribution nor is needed by one, also
  through libraries, and shares no service or settings type with another module;
- no plugin provides an ordinary value type such as `str` as a service.

The word names the plugins it was read from. A child that finds others installed ignores it. `heinzel.kernel._boot`
builds the child's kernel (`JobKernel`); the import guard and the lookups it shares with modules are here.
"""

import contextlib
import hashlib
import importlib.abc
import json
import os
import sys
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import asdict, dataclass
from importlib.machinery import ModuleSpec
from importlib.metadata import PackageNotFoundError, entry_points, requires
from types import ModuleType
from typing import Any, Protocol

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel.services.core._settings import Settings
from heinzel.services.install._receipt_pins import CORE_DISTRIBUTION
from heinzel.spec._basic_lets import Let, ServiceLet
from heinzel.spec._errors import HeinzelError
from heinzel.spec._lets import JobLet, RequirementLet, SettingsLet

ENTRY_POINT_GROUP = "heinzel.modules"
VARIABLE = "HEINZEL_JOB_START"
"""The environment variable of a child that carries its `JobStart`."""


class _Origin(Protocol):
    @property
    def distribution(self) -> str: ...
    @property
    def builtin(self) -> bool: ...


class _Record(Protocol):
    @property
    def qualname(self) -> str: ...
    @property
    def origin(self) -> _Origin: ...


class _Lets(Protocol):
    def lets[L: Let](self, kind: type[L]) -> Sequence[tuple[_Record, L]]: ...


class _Kernel(_Lets, Protocol):
    @property
    def modules(self) -> Sequence[_Record]: ...
    @property
    def errors(self) -> Mapping[str, str]: ...
    @property
    def settings(self) -> Settings: ...


@dataclass(frozen=True, slots=True)
class JobStart:
    """How one run may start."""

    distribution: str
    """The only plugin distribution to load; Core's own name for none."""
    installed: str
    """`installed_plugins` as the supervisor saw it."""

    def variable(self) -> str:
        """The value of `VARIABLE`."""
        return json.dumps(asdict(self))

    @classmethod
    def taken(cls, environment: MutableMapping[str, str] = os.environ) -> "JobStart | None":
        """What the supervisor said, removed so that nothing the job starts inherits it; None for a full start."""
        value = environment.pop(VARIABLE, None)
        if value is None:
            return None
        try:
            return cls(**json.loads(value))
        except (ValueError, TypeError):
            return None


def installed_plugins(settings: Settings) -> str:
    """A digest of the installed plugins, their versions and which modules are off."""
    found = sorted(
        (entry.name, entry.value, entry.dist.name if entry.dist else "", entry.dist.version if entry.dist else "")
        for entry in entry_points(group=ENTRY_POINT_GROUP)
    )
    state = [found, settings.plugins_enabled, sorted(settings.disabled_modules)]
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def job_starts(kernel: _Kernel) -> Mapping[str, JobStart]:
    """The jobs whose plugin may be loaded alone, by id; the others need a full start."""
    if not kernel.settings.plugins_enabled:
        return {}
    kinds: dict[type, list[_Record]] = {}
    for record, service in kernel.lets(ServiceLet):
        kinds.setdefault(service.provides, []).append(record)
    for record, declared in kernel.lets(SettingsLet):
        kinds.setdefault(declared.model, []).append(record)
    if any(plain(kind) and any(not r.origin.builtin for r in records) for kind, records in kinds.items()):
        return {}
    entries = entry_points(group=ENTRY_POINT_GROUP)
    if any(entry.dist is None for entry in entries):
        return {}
    apart = _apart({entry.dist.name for entry in entries if entry.dist})
    shared = {r.origin.distribution for records in kinds.values() if len(records) > 1 for r in records}
    broken = {name.partition(".")[0] for name in kernel.errors}
    shared |= {entry.dist.name for entry in entries if entry.dist and entry.name in broken}
    shared |= {record.origin.distribution for record in kernel.modules if record.qualname.partition(".")[0] in broken}
    alone = {CORE_DISTRIBUTION} | (apart - shared)
    asking = {record.qualname for record, _ in kernel.lets(RequirementLet)}
    installed = installed_plugins(kernel.settings)
    return {
        f"{record.qualname}:{let.name}": JobStart(record.origin.distribution, installed)
        for record, let in kernel.lets(JobLet)
        if not (let.resident or let.requires) and record.qualname not in asking and record.origin.distribution in alone
    }


def _apart(plugins: set[str]) -> set[str]:
    """The plugin distributions that neither need another of `plugins` nor are needed by one, also indirectly."""
    names = {canonicalize_name(name): name for name in plugins}
    tied: set[str] = set()
    for plugin in names:
        needed = _needed(plugin)
        if needed is None:
            tied.add(plugin)
        elif others := needed & names.keys() - {plugin}:
            tied |= {plugin, *others}
    return {name for key, name in names.items() if key not in tied}


def _needed(distribution: str) -> set[str] | None:
    """Every distribution `distribution` requires, also through others but not through Core; None if unreadable.

    Optional requirements count too: whether an extra was asked for is not recorded.
    """
    found: set[str] = set()
    ahead = [distribution]
    while ahead:
        try:
            declared = requires(ahead.pop()) or []
            names = {str(canonicalize_name(Requirement(line).name)) for line in declared}
        except PackageNotFoundError:
            continue  # not installed, so nothing of it can be loaded
        except InvalidRequirement:
            return None
        new = names - found - {canonicalize_name(CORE_DISTRIBUTION)}
        found |= new
        ahead += sorted(new)
    return found


def plain(kind: type[Any]) -> bool:
    """Whether `kind` is an ordinary value such as `str` or a `datetime`: no plugin provides one to a job's kernel."""
    return kind.__module__.partition(".")[0] in sys.stdlib_module_names


def loads_later(kernel: object) -> bool:
    """Whether `kernel` is a job's, which loads the other plugins when something asks for them."""
    return hasattr(type(kernel), "loaded_only")


def loaded_lets[L: Let](kernel: _Lets, kind: type[L]) -> Sequence[tuple[_Record, L]]:
    """The lets of a kind of the modules loaded now: all, or for a job's kernel Core's and its own plugin's."""
    with getattr(kernel, "loaded_only", contextlib.nullcontext)() if loads_later(kernel) else contextlib.nullcontext():
        return kernel.lets(kind)


class NeedsFullStartError(HeinzelError):
    """The job's plugin could not be loaded alone; nothing of the job ran yet, so the process may start again."""


class OtherPlugins(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Refuses an ordinary import of a plugin that is not loaded: it would skip the source checks of discovery.

    Once the job's kernel exists, such an import loads every plugin the checked way and gets that module.
    """

    def __init__(self, packages: Iterable[str]) -> None:
        """Watch the root packages of the plugins that are not loaded; `load` loads them all once it is set."""
        self.packages = frozenset(packages)
        self.load: Callable[[str], object] | None = None
        self.refused: str | None = None

    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> ModuleSpec | None:
        """Take over the import of a package in `packages`.

        Raises:
            ModuleNotFoundError: If the job's own plugin is still being loaded; the process then starts in full.
        """
        del path, target
        if fullname not in self.packages:
            return None
        if self.load is None:
            self.refused = fullname
            msg = f"{fullname} is not loaded for this job"
            raise ModuleNotFoundError(msg, name=fullname)
        return ModuleSpec(fullname, self)

    def create_module(self, spec: ModuleSpec) -> None:
        """Leave the placeholder to the import system; `exec_module` replaces it."""
        del spec

    def exec_module(self, module: ModuleType) -> None:
        """Put the module discovery loads in the place of the empty `module`; the import system then returns that one.

        Raises:
            ModuleNotFoundError: If discovery can't load it.
        """
        name = module.__name__
        del sys.modules[name]  # discovery loads a package only while nothing has its name
        if self.load is not None:
            self.load(name)
        if name not in sys.modules:
            msg = f"{name} could not be loaded"
            raise ModuleNotFoundError(msg, name=name)
