"""Finishes what an update left undone, from the daemon's own loop: a change half way, a proof still owed (ADR 0108).

`hz system update` finishes also when the files it installed never held still long enough to be compared, and notes
that. The web server asks for the proof at its automatic check, but there is none with automatic updates off or without
that server. So the background service asks as well, once an hour until it holds, whatever the update settings say.
It also asks at its start: macOS may have renumbered the disk, and then the unchanged tool is recorded again.

A change that ended half way (its process was killed, or an older hz gave up after uv) holds every job until somebody
finishes it. The background service starts all the same, so it does what `hz system doctor fix` would, at its start and
every few minutes. The supervised web server can't: its launcher waits until the change is finished.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from heinzel.kernel import CurrentUser, Kernel, OperationLet
from heinzel.kernel._logging import log_event
from heinzel.services.core._error_kind import broke
from heinzel.services.core._remembered import remembered
from heinzel.services.install._unsettled import UNPROVEN

logger = logging.getLogger(__name__)
EVERY = timedelta(hours=1)
LEFT_EVERY = timedelta(minutes=5)
"""As often as the web server asks the doctor (`heads/web/_self_heal.py`)."""
START_TRIES = 6
"""How often a start asks what a restart of the computer changed while nobody can tell, `LEFT_EVERY` apart."""
FINISH_SECONDS = 10.0
"""How long the service waits for a look when it ends, inside the time its manager gives it (`STOP_SECONDS`)."""
MODULE, OPERATION = "system", "prove-left"
"""The updater's own operation; a part of the system module imports no other part."""


class OwedProof:
    """Asked at every round of the loop; costs one look at two files while nothing is left to do."""

    def __init__(
        self,
        kernel: Kernel,
        state: Path,
        clock: Callable[[], datetime],
        left: Callable[[], bool] = lambda: False,
        *,
        starts: bool = False,
    ) -> None:
        """For the note in the state folder `state`; `left` says whether a change ended half way.

        `starts`: the first look asks in any case, for what a restart of the computer changed, and the next ones
        until there is an answer.
        """
        self._starts = START_TRIES if starts else 0
        self._kernel, self._note, self._clock, self._left = kernel, state / UNPROVEN, clock, left
        self._asked: datetime | None = None
        self._thread: threading.Thread | None = None
        self._left_change = False

    @property
    def left(self) -> bool:
        """Whether the last look saw a change that ended half way, being finished or not."""
        return self._left_change

    def look(self) -> bool:
        """Finish what is left on a thread beside the loop, if anything is; whether jobs wait for that now.

        A change that ended half way holds every job, so it is finished at once, and tried again after `LEFT_EVERY`.
        A proof holds nothing: an hour lies between two tries.
        """
        if self._thread is not None and self._thread.is_alive():
            return self._left_change
        self._left_change = self._left()
        if not self._starts and not self._left_change and not self._note.is_file():
            self._asked = None
            return False
        now = self._clock()
        asked = remembered(self._asked, now)
        if asked is not None and now - asked < (LEFT_EVERY if self._left_change or self._starts else EVERY):
            return False
        self._asked, self._starts = now, max(0, self._starts - 1)
        self._thread = threading.Thread(target=self._ask, name="hz-owed-proof", daemon=True)
        self._thread.start()
        return self._left_change

    def finish(self, seconds: float = FINISH_SECONDS) -> None:
        """Wait for the thread when the service ends: ended while it records, it would leave a change half way."""
        if self._thread is not None:
            self._thread.join(seconds)

    def _ask(self) -> None:
        try:
            for record, operation in self._kernel.lets(OperationLet):
                if record.qualname == MODULE and operation.name == OPERATION:
                    with self._kernel.resolve(CurrentUser).local("daemon"):
                        if self._kernel.invoke(operation) is not False:
                            self._starts = 0
        except Exception as exc:  # noqa: BLE001 - jobs go on; it is asked again in an hour
            log_event(logger, "daemon.owed_proof.failed", level=logging.WARNING, outcome="error", error=broke(exc))
