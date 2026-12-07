"""The owned web server, started by an update under a launcher the old code wrote, has it migrated by itself."""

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
