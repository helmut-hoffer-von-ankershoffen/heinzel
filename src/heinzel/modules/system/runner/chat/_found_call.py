"""Runs a change at a found MCP server once the person pressed its card (ADR 0162, 0197).

Three ends are told apart: done; failed, when the server was not reached or says itself that it did not work; and
uncertain, when the call was handed over and no answer came back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._unsure",
]

import logging
from typing import Any, Final, Literal

from heinzel import HeinzelError, Kernel
from heinzel.kernel import FOUND_MODULE, FoundMcpServers, redact_emails, untrusted
from heinzel.modules.system.runner.chat._models import ChatAction
from heinzel.modules.system.runner.chat._unsure import unsure
from heinzel.services.core._logging import log_event
from heinzel.services.session._account_server import ACCOUNT_SERVER
from heinzel.services.session._chat_writes import write_log
from heinzel.spec._outcomes import SaidNo, nobody_knows
from heinzel.spec._run_changes import Seal

log = logging.getLogger(__name__)

SAID_NO: Final = "The server says itself that it did not work."


def called(
    kernel: Kernel, session: str, found: ChatAction, limit: int
) -> tuple[Literal["done", "failed", "uncertain"], str]:
    """Call the tool with exactly the proposed arguments: how it ended, and what is kept of the answer.

    hz is the client of that server (`FoundMcpServers`); what it returns is untrusted data, kept redacted and cut.
    """
    if not kernel.provides(FoundMcpServers):
        return "failed", "No MCP client is available to run it"
    # The very program it was prepared for, also when another one takes the name at this moment.
    sealed: dict[str, Any] = {"same": Seal(write_log(kernel).salt(), found.stamp)} if found.stamp else {}
    server = found.module.removeprefix(FOUND_MODULE)
    if server.startswith(ACCOUNT_SERVER):  # an hz from before, still in memory, has none and knows no such word
        sealed["pressed"] = True
    try:
        value = kernel.resolve(FoundMcpServers).call(server, found.operation, dict(found.arguments), **sealed)
        # Cut before it is wrapped, so the end of the untrusted block is never cut off.
        said = untrusted(found.tool, value[:limit])
        return ("failed", f"{SAID_NO}\n{said}") if isinstance(value, SaidNo) else ("done", said)
    except HeinzelError as exc:
        if nobody_knows(exc):
            return "uncertain", unsure(found)
        return "failed", redact_emails(str(exc))
    except Exception:  # noqa: BLE001 - a bug in an action is recorded, never raised; the call may have gone out
        event = "runner.chat.confirm_failed"
        log_event(log, event, level=logging.ERROR, exc_info=True, action=found.id, session=session)
        return "uncertain", unsure(found)


__all__ = ["called"]
