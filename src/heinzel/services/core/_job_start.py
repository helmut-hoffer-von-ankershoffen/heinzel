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
import threading
from collections.abc import Callable, Generator, Mapping, MutableMapping, Sequence
from dataclasses import asdict, dataclass
from importlib.machinery import ModuleSpec, PathFinder
from importlib.metadata import PackageNotFoundError, entry_points, requires
from importlib.util import spec_from_file_location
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


class _Loaded(Protocol):
    @property
    def errors(self) -> Mapping[str, str]: ...


class OtherPlugins(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Keeps the plugins that are not loaded from an ordinary import, which would skip the source checks of discovery.

    Once the job's kernel exists, such an import loads every plugin the checked way and gets that module. While one
    thread loads them, only its own imports pass; an import on another thread fails at once instead of waiting: Python
    already holds the package's import lock for it, and the loading thread may be about to take that lock.
    """

    def __init__(self, packages: Mapping[str, str]) -> None:
        """Watch the root packages of the plugins that are not loaded, each with the name of its entry point."""
        self.packages = self._entries = dict(packages)
        self.load: Callable[[str], _Loaded | None] | None = None
        """Loads them all, or returns None if another thread is doing it; set once the job's kernel exists."""
        self.refused: str | None = None
        self._loader: int | None = None

    @contextlib.contextmanager
    def loading(self) -> Generator[None]:
        """Let this thread import them, and nobody else until the block ends; without an error, everybody then."""
        self._loader = threading.get_ident()
        try:
            yield
            self.packages = {}
        finally:
            self._loader = None

    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> ModuleSpec | None:
        """Take over the import of a package in `packages`; asking only where it is loads nothing.

        Raises:
            ModuleNotFoundError: If the job's own plugin is still being loaded; the process then starts in full.
        """
        del path, target
        if fullname not in self.packages or self._loader == threading.get_ident():
            return None
        if self.load is None:
            self.refused = fullname
            msg = f"{fullname} is not loaded for this job"
            raise ModuleNotFoundError(msg, name=fullname)
        real = PathFinder.find_spec(fullname)
        if real is None or real.origin is None:
            return ModuleSpec(fullname, self)
        return spec_from_file_location(
            fullname,
            real.origin,
            loader=self,  # type: ignore[arg-type]  # typeshed wants load_module, removed in 3.15
            submodule_search_locations=real.submodule_search_locations,
        )

    def create_module(self, spec: ModuleSpec) -> None:
        """Load every plugin, before the import system puts an empty module in place of the package.

        Discovery checks the source of a package only while nothing has its name, so that module must not exist yet.

        Raises:
            ImportError: If another thread is loading them.
        """
        name = spec.name
        found = self.load(name) if self.load is not None else None
        if found is None:
            msg = f"{name} can't be imported now: another thread is loading the plugins; try again"
            raise ImportError(msg, name=name)
        spec.loader_state = (
            sys.modules.get(name),
            found.errors.get(self._entries.get(name, name), "it is not a plugin that loads"),
        )

    def exec_module(self, module: ModuleType) -> None:
        """Put the module discovery loaded in the place of the empty `module`; the import system returns that one.

        Raises:
            ModuleNotFoundError: If discovery could not load it, with its reason.
        """
        name = module.__name__
        spec = module.__spec__
        loaded, problem = spec.loader_state if spec is not None else (None, "")
        if loaded is None:
            msg = f"{name} could not be loaded: {problem}"
            raise ModuleNotFoundError(msg, name=name)
        sys.modules[name] = loaded
