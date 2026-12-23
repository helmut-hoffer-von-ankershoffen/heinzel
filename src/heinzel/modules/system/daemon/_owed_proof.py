"""Makes up for the proof an update still owes, from the daemon's own loop (ADR 0108).

`hz system update` finishes also when the files it installed never held still long enough to be compared, and notes
that. The web server asks for the proof at its automatic check, but there is none with automatic updates off or without
that server. So the background service asks as well, once an hour until it holds, whatever the update settings say.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from heinzel.kernel import CurrentUser, Kernel, OperationLet
from heinzel.kernel._logging import log_event
from heinzel.services.core._remembered import remembered
from heinzel.services.install._unsettled import UNPROVEN

logger = logging.getLogger(__name__)
EVERY = timedelta(hours=1)
MODULE, OPERATION = "system", "prove-left"
"""The updater's own operation; a part of the system module imports no other part."""


class OwedProof:
    """Asked at every round of the loop; costs one look at a file while nothing is owed."""

    def __init__(self, kernel: Kernel, state: Path, clock: Callable[[], datetime]) -> None:
        """For the note in the state folder `state`."""
        self._kernel, self._note, self._clock = kernel, state / UNPROVEN, clock
        self._asked: datetime | None = None
        self._thread: threading.Thread | None = None

    def look(self) -> None:
        """Ask for the proof on a thread beside the jobs, if one is owed and the last try is an hour ago."""
        if not self._note.is_file():
            self._asked = None
            return
        now = self._clock()
        asked = remembered(self._asked, now)
        if (asked is not None and now - asked < EVERY) or (self._thread is not None and self._thread.is_alive()):
            return
        self._asked = now
        self._thread = threading.Thread(target=self._ask, name="hz-owed-proof", daemon=True)
        self._thread.start()

    def _ask(self) -> None:
        try:
            for record, operation in self._kernel.lets(OperationLet):
                if record.qualname == MODULE and operation.name == OPERATION:
                    with self._kernel.resolve(CurrentUser).local("daemon"):
                        self._kernel.invoke(operation)
        except Exception as exc:  # noqa: BLE001 - jobs go on; it is asked again in an hour
            log_event(logger, "daemon.owed_proof.failed", level=logging.WARNING, outcome="error", error=str(exc))
