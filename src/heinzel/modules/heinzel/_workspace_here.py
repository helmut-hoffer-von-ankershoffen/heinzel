"""How this workspace is, for its own Heinzels, its person and the workspaces it is connected to (ADR 0265).

What takes time (the installation, the service, the records of the Heinzels) is read in the background, at most once a
minute and only when somebody asks. An answer takes what is there; what isn't known yet, or was read some minutes ago,
is left out. How old it is goes by the time of day too: the other clock of macOS stands still while the Mac sleeps.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._activity",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._senses_so",
]

import logging
import re
import shutil
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from heinzel import CallIdentity, CurrentUser, OperationLet, __version__
from heinzel.kernel import Installation, ReleaseCache
from heinzel.modules.heinzel._activity import run_counts
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._senses import kind_of_mac
from heinzel.modules.heinzel._senses_so import is_so
from heinzel.modules.heinzel._workspace_facts import Facts, read_facts
from heinzel.services.core._error_kind import broke
from heinzel.services.core._identity import PRIVATE_READ
from heinzel.services.core._logging import log_event
from heinzel.spec._update_standing import UpdateStanding

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

EVERY: Final = 60.0
"""Seconds after which the next question has the facts read again."""
_TOO_OLD: Final = 3 * EVERY
"""Seconds after which what was read is no longer how it is now, and is not told."""
_LOW_DISK: Final = 5_000_000_000
"""Bytes free below which a disk is nearly full: an update and a day's work need about so much."""
_LOW_BATTERY: Final = 20
"""Percent, as for what a Heinzel senses of its own Mac."""
_LOOKED: Final = timedelta(days=2)
"""How old hz's last look for updates may be for “none waits”; older is not known."""


def _clocks() -> tuple[float, float]:
    return time.monotonic(), time.time()


def _in_the_background(read: Callable[[], None]) -> None:
    threading.Thread(target=read, name="heinzel-workspace-facts", daemon=True).start()


class OwnFacts:
    """The facts of this workspace, kept ready."""

    def __init__(self, kernel: "Kernel", sessions: "SessionCrud", user: CurrentUser) -> None:
        """Nothing is read before somebody asks."""
        self._kernel, self._sessions, self._user = kernel, sessions, user
        self._lock, self._reading = threading.Lock(), False
        self._kept, self._read_at = Facts(runs=__version__), (float("-inf"), float("-inf"))

    def __call__(self) -> Facts:
        """What is known now; it never waits and never raises. Of old facts only the version is told."""
        with self._lock:
            age = max(abs(now - then) for now, then in zip(_clocks(), self._read_at, strict=True))
            kept = self._kept if age < _TOO_OLD else Facts(runs=__version__)
            begins = not self._reading and age >= EVERY
            self._reading = self._reading or begins
        if begins:
            _in_the_background(self._refresh)
        return kept

    def _refresh(self) -> None:
        began, now = _clocks(), Facts(runs=__version__)  # from its beginning: the Mac may fall asleep in between
        try:
            now = self.read()
        finally:
            with self._lock:
                self._kept, self._read_at, self._reading = now, began, False

    def read(self) -> Facts:
        """Everything, read once; what can't be read is missing, and the rest is there."""
        found: dict[str, Any] = {"runs": __version__}
        for part, read in (
            ("installation", self._installation),
            ("mac", _mac),
            ("troubles", self._troubles),
            ("heinzels", self._heinzels),
        ):
            try:
                found |= read()
            except Exception as exc:  # noqa: BLE001 - one fact less, and the others are told
                log_event(logger, "heinzel.workspace.unread", level=logging.WARNING, part=part, error=broke(exc))
        return read_facts(found) or Facts(runs=__version__)

    def _installation(self) -> dict[str, Any]:
        kernel, installed = self._kernel, None
        installation = kernel.resolve(Installation)
        if installation.is_tool:
            installed = installation.polled_core_version()
        said = {"installed": installed, "channel": kernel.settings.update_channel}
        if kernel.provides(UpdateStanding) and kernel.resolve(UpdateStanding).failed_at() is not None:
            return said | {"update": "failed"}
        cache = ReleaseCache(kernel.settings.cache_dir)
        if newest := cache.newer_than(installed or __version__, kernel.settings.update_channel):
            return said | {"update": "waits", "newest": newest}
        looked = cache.ok_at
        known = looked is not None and datetime.now(UTC) - looked < _LOOKED
        return said | ({"update": "none"} if known else {})

    def _troubles(self) -> dict[str, Any]:
        so = {
            "busy": is_so(self._kernel, "mac busy") is True,
            "disk-low": shutil.disk_usage(self._kernel.settings.state_dir).free < _LOW_DISK,
            "battery-low": _battery_low(),
            "service-off": self._service_off(),
        }
        return {"troubles": [each for each, is_now in so.items() if is_now]}

    def _service_off(self) -> bool:
        """Whether the background service is set up and does not run; without one there is nothing to miss."""
        status = next(
            (
                let
                for at, let in self._kernel.lets(OperationLet)
                if (at.qualname, let.name) == ("system.daemon", "status")
            ),
            None,
        )
        if status is None:
            return False
        said = self._kernel.invoke(status)
        return bool(said.installed and (not said.loaded or said.stalled))

    def _heinzels(self) -> dict[str, Any]:
        identity = CallIdentity(self._user.owner(), "daemon", "workspace-facts", "hz", frozenset({PRIVATE_READ}))
        with self._user.using(identity):
            living = Others(JobJournal(self._sessions), "", hears_all=False).living()
            now = self._sessions.clock()
            return {"heinzels": len(living), "at_work": sum(run_counts(each.events, now).running for each in living)}


def _battery_low() -> bool:
    import psutil  # noqa: PLC0415 - only when somebody asks

    battery = psutil.sensors_battery()
    return battery is not None and battery.power_plugged is False and battery.percent < _LOW_BATTERY


def _mac() -> dict[str, Any]:
    """What kind of Mac this is, out of what a Heinzel senses of it; never which one."""
    said = kind_of_mac()
    found: dict[str, Any] = {}
    for part in said.split(", "):
        if memory := re.fullmatch(r"([0-9]{1,4}) GB memory", part):
            found["memory_gb"] = int(memory[1])
        elif part.startswith("macOS "):
            found |= {"system": "macOS", "system_version": part.removeprefix("macOS ")}
        elif part.startswith("Apple "):
            found["chip"] = part
        elif part.startswith("Linux"):
            found["system"] = "Linux"
        elif not found:
            found["mac"] = part
    return found


__all__ = ["EVERY", "OwnFacts"]
