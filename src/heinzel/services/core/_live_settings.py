"""What a long-running head takes up when the configuration files change, without a restart.

`hz ui serve`, the daemon and the MCP server boot one kernel and run for days. When a file changes, the kernel rereads
it (`Kernel.refresh_live_bindings`): every module's settings are built again, and each service and adapter that
resolved a changed one while it was built, directly or through another service, is forgotten so its next use builds it
afresh. Of the capability bindings only `LIVE_BINDINGS` follow; the others decide which plugin's services and grants a
head serves, and those checks expect them fixed.

A forgotten service is dropped, not stopped: whoever still holds it keeps the old one. So a service that reads module
settings must not own locks, threads or caches that have to be unique in the process. Not live: the kernel's own
`[hz]` settings (only `Kernel.fresh_settings` callers, such as doctor, see a change), services that took `Config`
itself, and what a head captured at its start.
"""

import logging
import threading
from collections.abc import Callable, Generator, MutableMapping
from contextlib import contextmanager
from functools import partial
from typing import Any

from pydantic import ValidationError

from heinzel.services.core._config import Config, config_file_stamp
from heinzel.services.core._logging import log_event
from heinzel.spec._capability_bindings import CAPABILITIES_SECTION, CapabilitySettings
from heinzel.spec._config import ModuleSettings
from heinzel.spec._errors import HeinzelError

logger = logging.getLogger("heinzel.kernel._kernel")  # the kernel's events, under the kernel's logger

LIVE_BINDINGS = frozenset({"agent_runner", "ai_access"})
"""Bindings a person picks in Settings > AI: a long-running head re-reads them before each call, with no restart.

Only these: other bindings decide which plugin's services and grants a head serves, and those checks expect them fixed.
"""

REBUILDS = 3
"""Builds of one service in a row while the files keep changing under it, before the last one is kept."""

type FileSettings = tuple[str, str | None, Callable[[], ModuleSettings]]
"""A module's settings section, its old name (ADR 0051) and the factory that builds them from the files."""


class LiveSettings:
    """The kernel's record of settings built from the files and of what each service and adapter resolved."""

    def __init__(self, config: Config) -> None:
        """Start from the files as `config` read them; nothing is built yet."""
        self.stamp = config_file_stamp(config)
        self.files: dict[type[ModuleSettings], FileSettings] = {}
        self.dependencies: dict[object, set[type[Any]]] = {}
        """What each service type and adapter factory resolved while it was built."""
        self.lock = threading.RLock()
        """Held while the files are taken up, and for every change to `dependencies`."""
        self.generation = 0
        """Counts the take-ups that left something stale; a build that saw it move may hold old settings."""
        self.stale_at: dict[object, int] = {}
        """The generation in which each service type, adapter factory or settings type last went stale."""
        self._pending: set[object] = set()
        """Settings types replaced by a take-up that did not finish: the next one forgets their readers."""
        self._building = threading.local()

    def _stack(self) -> list[object]:
        stack: list[object] = self._building.__dict__.setdefault("stack", [])
        return stack

    def used(self, kind: type[Any]) -> None:
        """Record that what is being built now resolved `kind`."""
        if stack := self._stack():
            with self.lock:
                self.dependencies.setdefault(stack[-1], set()).add(kind)

    @contextmanager
    def building(self, key: object) -> Generator[None]:
        """Record under `key` everything resolved until the block ends; what it read before is forgotten."""
        with self.lock:
            self.dependencies.pop(key, None)
        stack = self._stack()
        stack.append(key)
        try:
            yield
        finally:
            stack.pop()

    def build(self, call: Callable[[Callable[..., Any]], Any], factory: Callable[..., Any]) -> Any:  # noqa: ANN401
        """Build an adapter with `call`, recording the settings and services it reads."""
        return self.fresh_build(factory, partial(call, factory))

    def fresh_build(self, key: object, make: Callable[[], Any]) -> Any:  # noqa: ANN401 - any service or adapter
        """`make()` recorded under `key`, built again while a take-up during the build left `key` stale.

        A factory that ran while the files were taken up may have read the old settings; caching it would keep them
        until the next change. After `REBUILDS` tries in a row the last one is kept and the event logged.
        """
        generation = self.generation
        with self.building(key):
            instance = make()
        for _ in range(REBUILDS - 1):
            if self.stale_at.get(key, 0) <= generation:
                return instance
            generation = self.generation
            with self.building(key):
                instance = make()
        if self.stale_at.get(key, 0) > generation:
            log_event(logger, "kernel.settings.refresh", level=logging.WARNING, outcome="error", reason="kept changing")
        return instance

    def reread(self, config: Config) -> tuple[Config, CapabilitySettings] | None:
        """The files read again and their bindings, if they changed since; None if not, or if they can't be read."""
        stamp = config_file_stamp(config)
        if stamp == self.stamp:
            return None
        self.stamp = stamp
        try:
            fresh = config.reread()
            return fresh, fresh.settings(CapabilitySettings, CAPABILITIES_SECTION)
        except (HeinzelError, ValidationError) as exc:
            log_event(
                logger,
                "kernel.bindings.refresh",
                level=logging.WARNING,
                outcome="error",
                error_type=type(exc).__name__,
                reason="configuration unreadable; bindings kept",
            )
            return None

    def take_up(
        self,
        config: Config,
        factories: MutableMapping[type[Any], Callable[..., Any]],
        instances: MutableMapping[type[Any], object],
        built: MutableMapping[type[Any], object],
    ) -> set[object]:
        """Build the module settings from `config`; forget each service that read changed ones; return what read them.

        Settings a head bound or another factory replaced are not the files' to decide. A section the files now give
        invalid values keeps its settings and logs why. The set holds the changed settings types and every service
        type and adapter factory that read them, directly or through others; empty if nothing changed. A take-up that
        fails half-way logs why and is tried again with the next call: what it replaced is still forgotten then.
        """
        try:
            return self._take_up(config, factories, instances, built)
        except Exception as exc:  # noqa: BLE001 - a failed take-up must never fail the request that triggered it
            self.stamp = ()
            log_event(
                logger,
                "kernel.settings.refresh",
                level=logging.WARNING,
                outcome="error",
                error_type=type(exc).__name__,
                reason="take-up failed; tried again with the next call",
            )
            return set()

    def _take_up(
        self,
        config: Config,
        factories: MutableMapping[type[Any], Callable[..., Any]],
        instances: MutableMapping[type[Any], object],
        built: MutableMapping[type[Any], object],
    ) -> set[object]:
        changed, unbuilt = self._pending, set[object]()
        for model, (section, renamed, factory) in list(self.files.items()):
            if factories.get(model) is not factory:
                continue
            from_files = partial(config.settings, model, section, renamed_from=renamed)
            try:
                fresh = from_files()
            except (HeinzelError, ValidationError) as exc:
                log_event(
                    logger,
                    "kernel.settings.refresh",
                    level=logging.WARNING,
                    outcome="error",
                    section=section,
                    error_type=type(exc).__name__,
                    reason="invalid values; settings kept",
                )
                continue
            self.files[model] = (section, renamed, from_files)
            factories[model] = from_files
            current = built.get(model)
            if current is None:
                unbuilt.add(model)  # perhaps being built right now from the old files
            elif instances.get(model) is current and fresh != current:
                instances[model] = built[model] = fresh
                changed.add(model)
        stale = self._readers(changed | unbuilt)
        self.generation += 1
        self.stale_at |= dict.fromkeys(stale, self.generation)
        if not changed:
            return set()
        for kind in stale - changed - unbuilt:
            if isinstance(kind, type) and kind in built and built[kind] is instances.get(kind):
                instances.pop(kind, None)
                built.pop(kind, None)
        sections = sorted(section for model, (section, *_) in self.files.items() if model in changed)
        log_event(logger, "kernel.settings.refresh", outcome="ok", sections=",".join(sections), rebuilt=len(stale))
        self._pending = set()
        return stale

    def _readers(self, changed: set[object]) -> set[object]:
        stale = set(changed)
        grew = True
        with self.lock:
            dependencies = [(key, set(used)) for key, used in self.dependencies.items()]
        while grew:
            grew = False
            for key, used in dependencies:
                if key not in stale and used & stale:
                    stale.add(key)
                    grew = True
        return stale


def merged_bindings(current: CapabilitySettings, fresh: CapabilitySettings) -> tuple[CapabilitySettings, list[str]]:
    """`current` with the `LIVE_BINDINGS` of `fresh`, and the names of those that changed (none: `current` itself)."""
    changed = sorted(
        name
        for name in LIVE_BINDINGS
        if getattr(fresh, name) != getattr(current, name) or fresh.configured(name) != current.configured(name)
    )
    if not changed:
        return current, []
    values = {name: getattr(current, name) for name in type(current).model_fields}
    values |= {name: getattr(fresh, name) for name in LIVE_BINDINGS}
    fields_set = (current.model_fields_set - LIVE_BINDINGS) | (fresh.model_fields_set & LIVE_BINDINGS)
    return CapabilitySettings.model_construct(_fields_set=fields_set, **values), changed
