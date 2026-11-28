"""Compose the kernel's built-in service instances and lazy factories."""

from collections.abc import Callable
from pathlib import Path

from heinzel.kernel._config import KERNEL_SECTION, Config
from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._identity import CurrentUser
from heinzel.kernel._local_web import LocalWebRuntime
from heinzel.kernel._progress import Progress
from heinzel.kernel._prompter import Prompter
from heinzel.kernel._settings import Settings
from heinzel.kernel.install._installation import Installation
from heinzel.services.core import _composition

ServiceSet = _composition.ServiceSet


def _current_user() -> CurrentUser:
    """Build identity from trusted user settings only when a head actually needs it."""
    home = Path.home()
    state = Config.load(home).settings(Settings, KERNEL_SECTION).state_dir.expanduser()
    # Relative user settings must not implicitly select the repository a head happened to start in.
    return CurrentUser((state if state.is_absolute() else home / state) / "identity")


def default_services(overrides: ServiceSet) -> ServiceSet:
    """Create fresh per-kernel services, without building overridden defaults."""
    eager: dict[type[object], Callable[[], object]] = {
        Progress: Progress,
        LocalWebRuntime: LocalWebRuntime,
        Prompter: Prompter,
    }
    factories: dict[type[object], Callable[..., object]] = {
        Installation: Installation,
        CurrentUser: _current_user,
    }
    return _composition.build_service_set(overrides, eager=eager, lazy=factories)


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
