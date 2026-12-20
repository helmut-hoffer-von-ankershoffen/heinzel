"""Read-only facts supplied by a local app server; no listener, credential or restart authority."""

import sys as _sys
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import RLock

from heinzel.services.core._origins import validate_origins as _validate_origins

__all__ = ["Callable", "LocalWebRuntime", "OwnedWebFacts", "PersistentWeb", "RLock", "dataclass", "field"]


@dataclass(frozen=True, slots=True)
class LocalWebRuntime:
    """The app server's actual endpoint and active origin policy; absent when this process hosts no web app.

    Heads bind this value when constructing their server. Plugins may read it without importing a head, guessing
    its port from configuration or receiving a bearer credential. It proves construction state only; a client must
    still verify the serving instance before advertising external readiness. The origin set can be replaced by an
    explicit owner-authorized operation such as the Tailscale sharing toggle; each replacement is a complete,
    validated immutable set, so requests observe either the old or the new policy.
    """

    port: int | None = None
    loaded_origins: frozenset[str] = frozenset()
    _on_origins_removed: Callable[[frozenset[str]], None] | None = field(default=None, repr=False, compare=False)
    _origin_lock: RLock = field(default_factory=RLock, repr=False, compare=False)

    def apply_origins(self, origins: frozenset[str]) -> None:
        """Atomically replace the active policy with a fully validated origin set."""
        validated = _validate_origins(origins)
        with self._origin_lock:
            removed = self.loaded_origins - validated
            object.__setattr__(self, "loaded_origins", validated)
            if removed and self._on_origins_removed is not None:
                self._on_origins_removed(removed)

    def register_if_origin_allowed(self, origin: str, register: Callable[[], None]) -> bool:
        """Register an external session atomically with the current origin policy replacement."""
        with self._origin_lock:
            if origin not in self.loaded_origins:
                return False
            register()
            return True


@dataclass(frozen=True, slots=True)
class PersistentWeb:
    """Open an explicitly installed owned web server from the person's local CLI.

    The result is a session URL and must never appear in status, logs or remote heads. None means no owned
    persistent integration exists, so the CLI may keep its existing foreground behavior.
    """

    open_local: Callable[[], str | None]
    attach: Callable[[int, str | None], str] | None = None
    """Ensure the owned service runs and return its session link (`hz ui attach`); None where it can't.

    A `HeinzelError` with a `url` attribute is not a failure: the service runs at that link, without the part the
    error names (a browser bridge another program holds)."""


@dataclass(frozen=True, slots=True)
class OwnedWebFacts:
    """What any process (a CLI or MCP one too) may read of the owned running web app: its listener and origins.

    `read()` answers `(port, loaded origins)` after the same verification as `hz ui status` (the exact loaded
    service, its process and the runtime it published, over its private control socket); None when no owned web
    server answered or any answer is in doubt, and for a web server from before 0.9.59, which tells no origins. It
    holds no credential and grants nothing: only the web process itself may apply origins (`LocalWebRuntime`). A
    plugin compares a mapping against it to say ready from a CLI.
    """

    read: Callable[[], tuple[int, frozenset[str]] | None]


# Keep serialized references and type-based injection on the published ABI.
LocalWebRuntime.__module__ = "heinzel.kernel._local_web"
PersistentWeb.__module__ = "heinzel.kernel._local_web"
OwnedWebFacts.__module__ = "heinzel.kernel._local_web"

# Consumers of an old wheel may still hold instances, callbacks and locks. Adopt
# that module, filling only absent exports; a fresh facade has no classes yet.
_resident = _sys.modules.get("heinzel.kernel._local_web")
if _resident is not None and (hasattr(_resident, "LocalWebRuntime") or hasattr(_resident, "PersistentWeb")):
    for _name in __all__:
        if not hasattr(_resident, _name):
            setattr(_resident, _name, globals()[_name])
    _sys.modules[__name__] = _resident
