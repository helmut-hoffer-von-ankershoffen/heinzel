"""Authenticated, explicitly observed workspace versions; never infer a running daemon from its registration."""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from heinzel import __version__
from heinzel.kernel import HeinzelError, Installation, OperationLet

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

if TYPE_CHECKING:
    from heinzel.spec import _kernel_view


MAX_INTERVAL_MINUTES = 1440


class WorkspaceWebVersion(BaseModel):
    """The answering server's own loaded code and when this server instance was created."""

    version: str = Field(description="Core version loaded by the answering web server.")
    observed_since: datetime = Field(description="When this server instance was initialized; not process start time.")
    running_since: datetime | None = Field(
        default=None, description="OS-reported start time of the answering process; null when unavailable or invalid."
    )
    backend_ip: str | None = Field(
        default=None, description="Local HTTP server socket IP, not a proxy or client address; null when unavailable."
    )


class WorkspaceInstalledVersion(BaseModel):
    """The separately inspected installation, not a guess from the web server's imported package."""

    version: str | None = Field(default=None, description="Verified installed Core version, or null if unavailable.")
    updated_at: datetime | None = Field(default=None, description="Unknown unless an installation event is verified.")
    source: Literal["pypi", "release", "edge", "url", "git", "local"] | None = Field(
        default=None, description="Where the uv tool receipt installs Core from, without its ref; null if unknown."
    )
    channel: Literal["stable", "edge", "main"] | None = Field(
        default=None, description="The update channel this installation follows; null if unknown."
    )


class WorkspaceDaemonVersion(BaseModel):
    """The daemon's last verified tick, distinct from a currently running process."""

    running_version: str | None = Field(default=None, description="Unknown without a current process attestation.")
    running_since: datetime | None = Field(default=None, description="Unknown without a verified process start time.")
    last_observed_version: str | None = Field(
        default=None, description="Version reported by the last manager-bound tick."
    )
    last_observed_at: datetime | None = Field(default=None, description="When that manager-bound tick started.")
    observation_stale: bool | None = Field(
        default=None, description="Whether the last tick exceeds three recorded intervals; null when not calculable."
    )
    registered_at: datetime | None = Field(
        default=None,
        description="Time in the unit's install marker, not proof of current registration or a Core update time.",
    )
    loaded: bool | None = Field(
        default=None, description="True when the manager verified the unit loaded; otherwise unknown."
    )
    owned: bool | None = Field(
        default=None, description="True when the selected unit's manager identity was verified; otherwise unknown."
    )
    status_observed_at: datetime | None = Field(default=None, description="When this daemon status was obtained.")


class WorkspaceVersion(BaseModel):
    """Version facts read on this request, with missing evidence represented as null."""

    observed_at: datetime = Field(description="When this response's observations started.")
    web: WorkspaceWebVersion
    installed: WorkspaceInstalledVersion
    daemon: WorkspaceDaemonVersion


_SOURCES: dict[str, Literal["pypi", "release", "url", "git", "local"]] = {
    "index": "pypi",
    "release": "release",
    "url": "url",
    "ref": "git",
    "commit": "git",
    "default": "git",
    "local": "local",
}


def _source(installation: Installation) -> Literal["pypi", "release", "edge", "url", "git", "local"] | None:
    """The receipt's kind only: a local path or private URL never leaves the host."""
    try:
        pin = installation.core_pin()
    except (AttributeError, HeinzelError, OSError, ValueError, KeyError, TypeError):
        return None
    if pin is None:
        return None
    return "edge" if pin.is_edge else _SOURCES.get(pin.kind)


_CHANNELS: dict[str, Literal["stable", "edge", "main"]] = {"stable": "stable", "edge": "edge", "main": "main"}


def _channel(kernel: object) -> Literal["stable", "edge", "main"] | None:
    try:
        channel: object = getattr(
            getattr(kernel, "settings", None), "update_channel", None
        )  # every head kernel has settings
    except (AttributeError, HeinzelError, OSError, ValueError):
        return None
    return _CHANNELS.get(channel) if isinstance(channel, str) else None


def _installed(kernel: "_kernel_view.KernelView") -> WorkspaceInstalledVersion:
    try:
        installation = kernel.resolve(Installation)
        if installation.is_tool:
            version = installation.installed_core_version()
            return WorkspaceInstalledVersion(version=version, source=_source(installation), channel=_channel(kernel))
    except (HeinzelError, OSError, ValueError):
        pass
    return WorkspaceInstalledVersion()


def _past(value: object, now: datetime) -> datetime | None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value if value <= now else None


def _process_started(now: datetime) -> datetime | None:
    """Inspect this answering process, never a registered daemon or another installed backend."""
    import psutil  # noqa: PLC0415 - inspect the process only when workspace facts are requested

    try:
        timestamp = psutil.Process().create_time()
        if isinstance(timestamp, bool) or not isfinite(timestamp) or timestamp <= 0:
            return None
        return _past(datetime.fromtimestamp(timestamp, UTC), now)
    except (psutil.Error, OSError, OverflowError, TypeError, ValueError):
        return None


def _daemon(kernel: "_head_view.OperationKernel", now: datetime) -> WorkspaceDaemonVersion:
    try:
        operation = next(
            (
                op
                for record, op in kernel.lets(OperationLet)
                if (record.qualname, op.name) == ("system.daemon", "status")
            ),
            None,
        )
        if (
            operation is None
            or not operation.read_only
            or operation.private
            or (operation.heads is not None and "web" not in operation.heads)
            or not kernel.available(operation.func)
        ):
            return WorkspaceDaemonVersion()
        status = kernel.invoke(operation)
        if status is None:
            return WorkspaceDaemonVersion()
        observed = _past(getattr(status, "last_tick", None), now)
        version = getattr(status, "version", None)
        version = version if observed is not None and isinstance(version, str) and version else None
        interval = getattr(status, "last_tick_interval_minutes", None)
        stale = (
            (now - observed > timedelta(minutes=3 * interval))
            if (
                observed is not None
                and version is not None
                and type(interval) is int
                and 0 < interval <= MAX_INTERVAL_MINUTES
            )
            else None
        )
        return WorkspaceDaemonVersion(
            last_observed_version=version,
            last_observed_at=observed if version is not None else None,
            observation_stale=stale,
            registered_at=_past(getattr(status, "installed_at", None), now),
            loaded=True if getattr(status, "loaded", None) is True else None,
            owned=True if getattr(status, "owned", None) is True else None,
            status_observed_at=datetime.now(UTC),
        )
    except Exception:  # noqa: BLE001 - an unavailable status is not evidence about the daemon
        return WorkspaceDaemonVersion()


type _SlowPair = tuple[WorkspaceInstalledVersion, WorkspaceDaemonVersion]


class SlowWorkspaceFacts:
    """The installed-version and daemon-status checks, kept off the request path.

    Both can run subprocesses (the tool receipt, the service manager) that take seconds on a busy or just-woken
    host, longer than a client waits. A request answers from the last result and starts at most one background
    refresh once it is older than `ttl`; only the very first request waits, and for `first_wait` at most. Until a
    result exists the facts stay unknown, never guessed. The daemon part carries its own `status_observed_at`.
    """

    def __init__(
        self,
        kernel: "_head_view.OperationKernel",
        *,
        ttl: float = 10.0,
        first_wait: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._kernel = kernel
        self._ttl = ttl
        self._first_wait = first_wait
        self._clock = clock
        self._lock = threading.Lock()
        self._value: _SlowPair | None = None
        self._at = 0.0
        self._refresh: threading.Event | None = None

    def read(self) -> _SlowPair:
        with self._lock:
            value = self._value
            pending = None
            if self._refresh is None and (value is None or self._clock() - self._at >= self._ttl):
                pending = self._refresh = threading.Event()
                threading.Thread(target=self._run, args=(pending,), name="hz-workspace-facts", daemon=True).start()
        if value is None and pending is not None:
            pending.wait(self._first_wait)
            with self._lock:
                value = self._value
        return value or (WorkspaceInstalledVersion(), WorkspaceDaemonVersion())

    def _run(self, done: threading.Event) -> None:
        try:
            value = (_installed(self._kernel), _daemon(self._kernel, datetime.now(UTC)))
        except Exception:  # noqa: BLE001 - a failed check keeps the last result; the next request tries again
            value = None
        with self._lock:
            if value is not None:
                self._value, self._at = value, self._clock()
            self._refresh = None
        done.set()


def observe(
    kernel: "_head_view.OperationKernel", initialized: datetime, facts: SlowWorkspaceFacts | None = None
) -> WorkspaceVersion:
    """The version facts of this server: what it runs is read now.

    What is installed and what the daemon last said are read now too, or with `facts` from its background result.
    """
    now = datetime.now(UTC)
    installed, daemon = facts.read() if facts is not None else (_installed(kernel), _daemon(kernel, now))
    return WorkspaceVersion(
        observed_at=now,
        web=WorkspaceWebVersion(version=__version__, observed_since=initialized, running_since=_process_started(now)),
        installed=installed,
        daemon=daemon,
    )
