"""Ask a running web server of one's own to replace itself, for an update that may not use the service manager."""

__lazy_modules__ = [
    "heinzel.modules.system.lifecycle",
    "heinzel.modules.system.lifecycle._web_refresh",
]

from typing import TYPE_CHECKING

from heinzel.kernel import HeinzelError, private_read
from heinzel.modules.system.lifecycle import _web_support as support
from heinzel.modules.system.lifecycle._web_refresh import spare_own

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue


class AskedRestart:
    """The restart over the server's private control channel."""

    if TYPE_CHECKING:
        runtime: Path

        def _record(self) -> dict[str, JsonValue] | None: ...
        def _manager(self, record: dict[str, JsonValue] | None, *, status: bool = False) -> tuple[bool, int | None]: ...
        def _control(self, record: dict[str, JsonValue], pid: int, command: str) -> dict[str, JsonValue]: ...

    def ask_to_restart(self) -> str:
        """Ask the running owned server to replace itself, using no service-manager command beyond inspection.

        For an update over SSH. The server checks for an unfinished installation change itself.

        Raises:
            HeinzelError: If exact ownership cannot be established, or the server is this process.
            OSError: If its control channel does not answer.
        """
        record = self._record()
        loaded, pid = self._manager(record, status=True)
        spare_own(pid)
        if record is None or not loaded or pid is None:
            msg = "No owned running web service can restart."
            raise HeinzelError(msg)
        return str(self._control(record, pid, "restart")["instance"])

    def recorded_instance(self) -> str | None:
        """The instance the server's own runtime record names; None when there is none to read."""
        try:
            return str(support.RECORD.validate_json(private_read(self.runtime))["instance"]) or None
        except (OSError, ValueError, KeyError, HeinzelError):
            return None
