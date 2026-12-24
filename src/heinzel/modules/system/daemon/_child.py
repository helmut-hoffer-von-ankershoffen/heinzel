"""One running child of the resident scheduler, as the scheduler sees it: `ProcessChild` is the real one."""

from typing import Protocol


class Child(Protocol):
    """One running child process, as the scheduler sees it."""

    @property
    def pid(self) -> int:
        """Its process id."""
        ...

    def poll(self) -> int | None:
        """Its exit code once it ended, else None."""
        ...

    def terminate(self) -> None:
        """Ask its process group to stop (SIGTERM)."""
        ...

    def kill(self) -> None:
        """Kill its process group (SIGKILL) and reap it."""
        ...

    def rss_mb(self) -> float | None:
        """The memory it and its descendants hold, in RAM or not, in MB; None when unknown."""
        ...

    def known_mb(self) -> float:
        """The memory of it and the descendants the last `rss_mb` found, in MB, without looking for others."""
        ...

    def waited_seconds(self) -> float | None:
        """How long it and those descendants waited for a processor so far, added up; None when unknown."""
        ...

    def cpu_seconds(self) -> float | None:
        """The CPU time it and its descendants used so far, in seconds; None when unknown."""
        ...

    def word(self) -> bytes | None:
        """What it told about when something is due next, once it ended; None if nothing (`_nothing_due`)."""
        ...
