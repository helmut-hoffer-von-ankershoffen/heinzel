"""Construct per-kernel service sets from factories supplied by the runtime root."""

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from heinzel.services.core._config import Config
from heinzel.services.core._settings import Settings
from heinzel.spec._config import KERNEL_SECTION
from heinzel.spec._errors import HeinzelError


def _published[T](contract: type[T]) -> type[T]:
    """Retain the published class when an old composition root is already resident."""
    contract.__module__ = "heinzel.kernel._compose"
    owner = sys.modules.get(contract.__module__)
    if owner is None:
        return contract
    return cast("type[T]", vars(owner).get(contract.__name__, contract))


@_published
@dataclass(frozen=True, slots=True)
class ServiceSet:
    """Services supplied by the host, with injectable types as keys.

    Instances take precedence over factories. Factories use the kernel's normal
    dependency injection and caching. Each kernel copies the supplied mappings.
    """

    instances: Mapping[type[object], object] = field(default_factory=dict[type[object], object])
    factories: Mapping[type[object], Callable[..., object]] = field(
        default_factory=dict[type[object], Callable[..., object]]
    )


def build_service_set(
    overrides: ServiceSet,
    *,
    eager: Mapping[type[object], Callable[[], object]],
    lazy: Mapping[type[object], Callable[..., object]],
) -> ServiceSet:
    """Build fresh defaults in declaration order, without invoking overridden factories.

    Runtime types and factories are ports supplied by the composition root so an
    existing process keeps its resident types across an installed-wheel update.
    Lazy factories remain untouched for the kernel's typed resolver and cache.
    Factory exceptions propagate unchanged to the caller.
    """
    supplied = overrides.instances.keys() | overrides.factories.keys()
    instances = {kind: create() for kind, create in eager.items() if kind not in supplied}
    return ServiceSet(instances, dict(lazy))


def home_current_user[T](user: Callable[[Path], T]) -> T:
    """Build identity from trusted user settings only, when a head actually needs it (ADR 0068).

    The state folder comes from user scope (`Config.load(Path.home())`), so a repository's `hz.toml` never selects
    where the owner is stored; a relative user value is anchored to the home directory, not the working folder.
    """
    home = Path.home()
    state = Config.load(home).settings(Settings, KERNEL_SECTION).state_dir.expanduser()
    return user((state if state.is_absolute() else home / state) / "identity")


def default_services(overrides: ServiceSet, *, root: Mapping[str, Any]) -> ServiceSet:
    """Create fresh per-kernel services, without building overridden defaults.

    `root` is the composition root's namespace (`heinzel.kernel._compose`), read at call time: it supplies the
    runtime types, so a resident process keeps its own classes and a patch set on the root still applies.
    """
    eager: dict[type[object], Callable[[], object]] = {
        root["Progress"]: root["Progress"],
        root["LocalWebRuntime"]: root["LocalWebRuntime"],
        root["Prompter"]: root["Prompter"],
    }
    factories: dict[type[object], Callable[..., object]] = {
        root["Installation"]: root["Installation"],
        root["CurrentUser"]: root["_current_user"],
    }
    return build_service_set(overrides, eager=eager, lazy=factories)


def apply_host_services(
    services: ServiceSet,
    instances: dict[type, object],
    factories: dict[type, Callable[..., object]],
    providers: dict[type, str],
    protected: frozenset[type],
) -> None:
    """Apply host overrides after module registration, retaining instance precedence.

    Raises:
        HeinzelError: If an override replaces a kernel-owned binding.
    """
    supplied = services.instances.keys() | services.factories.keys()
    if supplied & protected:
        msg = "Host services cannot replace the kernel, configuration, settings, or capability view."
        raise HeinzelError(msg)
    for kind in supplied:
        providers.pop(kind, None)
    factories.update(services.factories)
    instances.update(services.instances)


apply_host_services.__module__ = "heinzel.kernel._compose"  # the root re-exports this very function
