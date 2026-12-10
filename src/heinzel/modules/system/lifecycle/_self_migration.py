"""The owned web server, restarted by an update under a launcher the old code wrote, has that launcher migrated.

An update restarts the web server into the new code, but under the launcher and unit the old code wrote. When the new
code finds them historical (`hz ui status`: "needs migration"), the server starts `hz ui install` with the recorded
port, outside its own job, because stopping the job ends every process in it (`outside_job` of the manager's
commands). That command stops this server, rewrites the launcher and loads it, so an update needs no command of the
person. A migration to this server's own generation that a sleep or shutdown interrupted is finished the same way.
Nothing starts for another generation (a foreground server, a job not this one), any other pending transition (`hz ui
status` names its command) or a pending installation change.
"""

__lazy_modules__ = ["heinzel.modules.system.lifecycle._service"]

import logging

from heinzel import Kernel
from heinzel.kernel._logging import log_event
from heinzel.modules.system.lifecycle._service import WebService

logger = logging.getLogger(__name__)


def migrate_own_launcher(kernel: Kernel, generation: str) -> bool:
    """`WebService.migrate_from_job` for this person's service; True if the migration started. Never raises.

    A failure leaves the server running as it is: `hz ui status` still names the migration, `hz ui install` does it.
    """
    try:
        started = WebService.for_user(kernel).migrate_from_job(generation)
    except Exception as exc:  # noqa: BLE001 - the running server must never fail on its own launcher's migration
        log_event(logger, "web.launcher.migration_failed", level=logging.WARNING, error_type=type(exc).__name__)
        return False
    if started:
        log_event(logger, "web.launcher.migration_started", level=logging.INFO)
    return started
