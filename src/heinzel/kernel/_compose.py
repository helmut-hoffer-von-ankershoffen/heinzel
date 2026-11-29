"""Compose the kernel's built-in service instances and lazy factories: the composition root.

The defaults are built by `heinzel.services.core._composition`; this root only names the runtime types it composes,
imported from their published paths so a resident process keeps its own classes, and passes its namespace along, so a
patch set here still applies to the next kernel.
"""

import functools

from heinzel.kernel._identity import CurrentUser
from heinzel.kernel._local_web import LocalWebRuntime
from heinzel.kernel._progress import Progress
from heinzel.kernel._prompter import Prompter
from heinzel.kernel.install._installation import Installation
from heinzel.services.core import _composition

ServiceSet = _composition.ServiceSet
apply_host_services = _composition.apply_host_services
_current_user = functools.partial(_composition.home_current_user, CurrentUser)
"""Identity from trusted user settings only, built when a head needs it."""
default_services = functools.partial(_composition.default_services, root=globals())
"""Fresh per-kernel services, without building overridden defaults: `default_services(overrides)`."""

__all__ = [
    "CurrentUser",
    "Installation",
    "LocalWebRuntime",
    "Progress",
    "Prompter",
    "ServiceSet",
    "apply_host_services",
    "default_services",
]
