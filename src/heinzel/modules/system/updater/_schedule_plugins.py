"""What the automatic update schedule asks the update engine about plugins, which it does not import.

The kernel provides the engine as `ScheduledPlugins`; the schedule, which the web head loads, knows only this. A base
class rather than a protocol, so that the kernel can inject it by type like `ReleaseSource`.
"""

from collections.abc import Sequence

from heinzel.kernel import CorePin


class ScheduledPlugins:
    """Skipped and kept plugins, and what makes an automatic update wait for one."""

    def release_readable(self) -> list[str]:
        """Update again each plugin skipped once whose repository can be read now; their names."""
        raise NotImplementedError

    def blocker(self, core: str | None, current: str) -> str | None:
        """Why an automatic update to `core` waits for the person's choice about a plugin; None when it doesn't."""
        raise NotImplementedError

    def held_names(self, plugins: Sequence[CorePin]) -> frozenset[str]:
        """The plugins installed from their own files: never moved by an update."""
        raise NotImplementedError

    def kept_names(self, plugins: Sequence[CorePin]) -> frozenset[str]:
        """The held plugins kept by choice, until undone."""
        raise NotImplementedError

    def original_pins(self, plugins: Sequence[CorePin]) -> list[CorePin]:
        """`plugins` with each held one named by the source it came from."""
        raise NotImplementedError
