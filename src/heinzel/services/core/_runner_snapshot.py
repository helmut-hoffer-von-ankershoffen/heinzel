"""A private, comparable snapshot of the owning runner module's current configuration.

`heinzel.kernel._runner_snapshot` stays the published path and is this very module: every class and function keeps it as
its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

from dataclasses import dataclass, field

from heinzel.services import _resident
from heinzel.services.core._config import Config
from heinzel.spec._errors import HeinzelError


@dataclass(frozen=True, slots=True)
class RunnerSnapshot:
    """The selected executable/model and an opaque full-configuration change detector."""

    claude_executable: str
    model: str | None
    revision: str = field(repr=False)


class RunnerSnapshotProvider:
    """Host service implemented by the runner owner, never by the model or request payload."""

    def snapshot(self, _config: Config) -> RunnerSnapshot:
        """Refuse when the owning runner module has not supplied its implementation.

        Raises:
            HeinzelError: Always for this base service.
        """
        msg = "The configured runner snapshot is unavailable"
        raise HeinzelError(msg)


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._runner_snapshot")
