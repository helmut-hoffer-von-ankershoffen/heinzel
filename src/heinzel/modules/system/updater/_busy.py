"""Another installation change holds the tool now: an automatic update waits for it instead of failing.

A `hz system update`, a plugin add or a daemon handover writes its gate (`installation_mutation_paths`) before it
changes anything and removes it when it is done; the daemon's self-heal archives the gate of one whose process died.
While a gate is there an automatic update changes nothing either way, so that moment is work in progress, like a chat
answer: the countdown waits and the update tries again minutes later, never six hours later with a message for the
person. A gate still there after `BUSY_LIMIT` is no longer someone else's work in progress: the update then runs and
reports the refusal the ordinary way, so the Updates pane says what holds it.
"""

from datetime import timedelta
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import installation_mutation_pending

BUSY_RETRY = timedelta(minutes=5)
"""How soon an update that met another installation change tries again."""
BUSY_LIMIT = timedelta(hours=2)
"""How long a gate counts as another change in progress; longer is a stale gate that the pane names."""
BUSY = "another installation change"
"""What `waiting_for` says while a gate is there."""


class InstallationBusyError(HeinzelError):
    """Another installation change holds the tool; nothing was changed, and a later attempt may go ahead."""


def gate_present(prefix: Path, state: Path) -> bool:
    """Whether any installation change gate is there now; doubt (an unreadable path) counts as there."""
    return installation_mutation_pending(prefix, state)
