"""What the person allowed each connector when they last signed in to it (ADR 0136).

Some vendors' tools don't tell which grants hold, least of all once the sign-in has ended. The next sign-in then asks
for what was asked for last time; when hz does not know that, the person is asked. One small file for each connector,
with the names of its grants; never an account, an address or a secret.
"""

import contextlib
import json
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import private_read, private_write

FOLDER = "sign-in-grants"


class SignInGrants:
    """The grants of each connector's last sign-in that succeeded."""

    def __init__(self, state: Path) -> None:
        """Keep them below hz's `state` folder."""
        self._folder = state / FOLDER

    def of(self, connector: str) -> frozenset[str] | None:
        """What `connector` was last allowed; None when hz does not know."""
        try:
            kept = json.loads(private_read(self._folder / f"{connector}.json"))
        except (HeinzelError, OSError, ValueError):
            return None
        names = frozenset(item for item in kept if isinstance(item, str)) if isinstance(kept, list) else frozenset()
        return names or None

    def keep(self, connector: str, grants: frozenset[str]) -> None:
        """Remember them; one that can't be written only means that the person is asked next time."""
        with contextlib.suppress(HeinzelError, OSError):
            private_write(self._folder / f"{connector}.json", json.dumps(sorted(grants)) + "\n")

    def forget(self, connector: str) -> None:
        """After a sign-out, or a sign-in hz did not run and so does not know: the person is asked next time."""
        with contextlib.suppress(OSError):
            (self._folder / f"{connector}.json").unlink()
