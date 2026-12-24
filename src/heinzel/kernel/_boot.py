"""Boot: load the configuration, discover every module and build the kernel. What heads call on start-up.

One run of a scheduled job may boot through `boot_job`: loading every installed plugin is half the cost of a run that
mostly finds nothing to do (ADR 0169). Nothing there guesses what a job needs. `JobKernel` answers alone only what
other plugins can't change: a service or settings that Core or the job's own plugin provides. Everything else,
including whatever `Kernel` learns later, loads the other plugins first, through the same discovery and source checks
as an ordinary start, and is then answered by the complete kernel. What was built until then stays.

A command of Core that a person runs starts the same way, with no plugin (`plugins_later`): a third of such commands
never ask for one.
"""

import contextlib
import contextvars
import email.policy
import logging
import mimetypes
import sys
import threading
from collections.abc import Callable, Generator, Iterable, Mapping
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from heinzel.kernel._bindings import CapabilityView
from heinzel.kernel._config import KERNEL_SECTION, Config
from heinzel.kernel._discovery import ENTRY_POINT_GROUP, discover
from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._injection_types import injected_type
from heinzel.kernel._kernel import Kernel, ModuleRecord
from heinzel.kernel._logging import log_event
from heinzel.kernel._settings import Settings
from heinzel.kernel._source_loading import SourceDiscovery
from heinzel.services.core._config import config_file_stamp
from heinzel.services.core._job_start import JobStart, NeedsFullStartError, OtherPlugins, installed_plugins, plain
from heinzel.services.core._live_settings import LiveSettings
from heinzel.services.install._receipt_pins import CORE_DISTRIBUTION

logger = logging.getLogger(__name__)

_installed_sources = SourceDiscovery(installed=True)
_later = contextvars.ContextVar("heinzel_plugins_later", default=False)
# Fixed host bootstrap for MIME parsing, independent of any plugin declaration.
_host_runtime = (email.policy, mimetypes)


@contextlib.contextmanager
def plugins_later() -> Generator[None]:
    """Let an ordinary `boot` in this context load the plugins only when something asks for what they may change."""
    token = _later.set(True)
    try:
        yield
    finally:
        _later.reset(token)


def boot(
    settings: Settings | None = None,
    *,
    source_discovery: "SourceDiscovery | None" = None,
    builtin_only: bool = False,
    cwd: Path | None = None,
    maintenance: bool = False,
) -> Kernel:
    """Discover modules and register a kernel without constructing their services.

    Hosts may explicitly exclude all plugin entry points and select a configuration scope for local maintenance.
    The ordinary default still discovers enabled plugins and loads configuration from the current directory.
    Explicit built-in maintenance registers disabled owners for inventory only; it constructs no feature providers.

    Raises:
        ValueError: If maintenance is requested without excluding external plugins.
    """
    if maintenance and not builtin_only:
        msg = "Host maintenance requires built-in-only discovery."
        raise ValueError(msg)
    config = Config.load(cwd)
    settings = settings or config.settings(Settings, KERNEL_SECTION)
    if _later.get() and settings.plugins_enabled and not builtin_only and source_discovery is None:
        return _boot_alone(CORE_DISTRIBUTION, settings, config)
    source_discovery = source_discovery or _installed_sources
    if maintenance:
        # Disabled feature owners must still expose their already-installed lifecycle inventory.
        settings = settings.model_copy(update={"disabled_modules": frozenset()})
    records, errors = discover(plugins=not builtin_only and settings.plugins_enabled, source_discovery=source_discovery)
    return Kernel(settings, records, errors, config, source_discovery=source_discovery)


type Found = tuple[Iterable[ModuleRecord], Mapping[str, str]]
"""What discovery returns: the modules, and the plugins that failed to load."""

_OWN = frozenset(
    {
        *("complete", "complete_now", "loaded_only"),
        *("_answers_alone", "_complete", "_find_all", "_full", "_loader", "_scope", "_turn"),
    }
)
"""What `JobKernel` adds; it stays its own once the kernel is complete."""

ANSWERED_ALONE = _OWN | {
    # Asking: the methods below, or `Kernel`'s own where they only go through these.
    *("available", "bind", "call", "fresh_settings", "invoke", "provides", "refresh_live_bindings", "resolve"),
    *("_available", "_inject"),
    # What those read: Core's and the job's plugin's own registrations, which other plugins only add to.
    *("config", "settings", "_callback_owners", "_factories", "_factory_instances", "_instances", "_live"),
    *("_unavailable", "capability_settings"),
}
"""All a `JobKernel` answers before the other plugins are loaded; every other name loads them first."""


class JobKernel(Kernel):
    """A kernel with one plugin that becomes the complete one when asked for anything other plugins may change."""

    def __init__(
        self,
        settings: Settings,
        found: Found,
        config: Config,
        *,
        find_all: Callable[[], Found],
        source_discovery: SourceDiscovery | None = None,
    ) -> None:
        """Register `found`; `find_all` discovers every plugin, at most once."""
        self._full: Kernel | None = None
        self._loader: int | None = None
        self._turn = threading.Lock()
        self._scope = threading.local()
        self._find_all = find_all
        with self.loaded_only():
            super().__init__(settings, *found, config, source_discovery)

    def __getattribute__(self, name: str) -> Any:  # noqa: ANN401 - whatever `Kernel` has
        """Answer from the complete kernel once there is one; before, only `ANSWERED_ALONE` needs none."""
        own = super().__getattribute__
        if name.startswith("__"):
            return own(name)
        if (full := own("__dict__").get("_full")) is not None:
            return own(name) if name in _OWN else getattr(full, name)
        if name in ANSWERED_ALONE or own("_answers_alone")():
            return own(name)
        return getattr(own("complete")(name), name)

    def _answers_alone(self) -> bool:
        return getattr(self._scope, "depth", 0) > 0

    @contextlib.contextmanager
    def loaded_only(self) -> Generator[None]:
        """Let this thread look only at what is loaded: for a question whose answer other plugins can't change."""
        self._scope.depth = getattr(self._scope, "depth", 0) + 1
        try:
            yield
        finally:
            self._scope.depth -= 1

    def provides(self, kind: object) -> bool:
        """As `Kernel.provides`: Core or the job's plugin provides it, or any plugin once all are loaded."""
        if super().provides(kind):
            return True
        kind = injected_type(kind)
        if not isinstance(kind, type) or plain(kind) or self._answers_alone():
            return False
        return self.complete(kind.__name__).provides(kind)

    def resolve[T](self, kind: type[T]) -> T:
        """As `Kernel.resolve`; the capability view and a type nothing loaded provides need every plugin."""
        if not self._answers_alone() and (kind is CapabilityView or not self.provides(kind)):
            return self.complete(kind.__name__).resolve(kind)
        return super().resolve(kind)

    def refresh_live_bindings(self) -> bool:
        """As `Kernel.refresh_live_bindings`; changed files are taken up by the complete kernel."""
        if config_file_stamp(self.config) == self._live.stamp:
            return False
        return self.complete("changed settings").refresh_live_bindings()

    def complete(self, asked: str) -> Kernel:
        """Load every other plugin, once, and return the complete kernel; `asked` is what needed them, for the log.

        A thread that asks while another one loads them waits for it. An import never comes here: it holds Python's
        lock of the package, which the loading thread may need (`OtherPlugins`, `complete_now`).

        Raises:
            HeinzelError: If loading them asks for them again.
        """
        if self._loader == threading.get_ident():
            msg = f"Loading every plugin asked for {asked}, which needs every plugin."
            raise HeinzelError(msg)
        with self._turn:
            return self._complete(asked)

    def complete_now(self, asked: str) -> Kernel | None:
        """As `complete`, but None instead of waiting while another thread loads the plugins."""
        if not self._turn.acquire(blocking=False):
            return None
        try:
            return self._complete(asked)
        finally:
            self._turn.release()

    def _complete(self, asked: str) -> Kernel:
        """Load the other plugins, if nobody did; this thread has the turn. No lock of the settings is held for it."""
        if self._full is None:
            self._loader = threading.get_ident()
            try:
                log_event(logger, "kernel.job.completed", asked=asked)
                found = self._find_all()
                with self._live.lock:
                    self._full = _CompleteKernel(self, found)
            finally:
                self._loader = None
        return self._full


class _CompleteKernel(Kernel):
    """The kernel with every plugin, holding what the job's kernel already built; injected as that one."""

    def __init__(self, started: JobKernel, found: Found) -> None:
        self._started_live = started._live  # noqa: SLF001 - the same kernel, completed
        with started.loaded_only():
            super().__init__(started.settings, *found, started.config, started.source_discovery)
            built, made = started._instances, started._factory_instances  # noqa: SLF001 - as above
            own = {CapabilityView}  # with every plugin's adapters; the earlier one was never handed out
            self._instances |= {kind: instance for kind, instance in dict(built).items() if kind not in own}
            self._instances[Kernel] = started
            self._factory_instances |= made

    @property
    def _live(self) -> LiveSettings:  # the record of what was built moves over
        return self._started_live

    @_live.setter
    def _live(self, value: LiveSettings) -> None:
        del value


def boot_job(start: JobStart, *, cwd: Path | None = None) -> Kernel:
    """Boot for one run with only the plugin `start` names, or in full if what is installed changed since.

    Raises:
        NeedsFullStartError: If that plugin can't be loaded alone; no code of the job ran.
    """
    config = Config.load(cwd)
    settings = config.settings(Settings, KERNEL_SECTION)
    if start.installed != installed_plugins(settings):
        return boot(settings, cwd=cwd)
    return _boot_alone(start.distribution, settings, config)


def _boot_alone(distribution: str, settings: Settings, config: Config) -> JobKernel:
    """The kernel with only the plugin of `distribution`, or with none for Core's own name.

    Raises:
        NeedsFullStartError: If that plugin can't be loaded alone.
    """
    sources = _installed_sources
    others = OtherPlugins(
        {
            entry.module: entry.name
            for entry in entry_points(group=ENTRY_POINT_GROUP)
            if entry.dist is None or entry.dist.name != distribution
        }
    )
    sys.meta_path.insert(0, others)
    records, errors = discover(source_discovery=sources, only={distribution})
    if errors or others.refused:
        problem = others.refused or "; ".join(errors.values())
        msg = f"{distribution} can't be loaded alone: {problem}"
        raise NeedsFullStartError(msg)
    context = contextvars.copy_context()  # what this start skips, such as view bundles, a later load skips too

    def find_all() -> Found:
        with others.loading():
            return context.run(discover, source_discovery=sources)

    kernel = JobKernel(settings, (records, errors), config, find_all=find_all, source_discovery=sources)
    others.load = kernel.complete_now
    return kernel
