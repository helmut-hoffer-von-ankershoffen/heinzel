"""What a found server's tool does beyond being called, as a connector of the Claude account needs it (ADR 0216).

hz knows only the names of a connector's tools until a Heinzel wants one, what such a place answers is the person's own,
and a look that would tell another place of it waits for their press.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import logging
from collections.abc import Callable, Mapping
from typing import Any

from heinzel.services.core._logging import log_event
from heinzel.services.session._account_server import ACCOUNT_SERVER
from heinzel.services.session._chat_services import FoundMcpServers, FoundMcpTool
from heinzel.services.session._chat_writes import guarded_audit
from heinzel.services.session._data_guard import goes_on_a_card
from heinzel.services.session._data_heard import note_stranger
from heinzel.services.session._place_heard import note_place
from heinzel.services.session._stays_private import keep_profile
from heinzel.spec._agent_write_policy import AgentWriteLog, Caller, WriteOutcome
from heinzel.spec._errors import HeinzelError
from heinzel.spec._private_data import DataRights

log = logging.getLogger("heinzel.kernel.session._chat_tools")


def is_untold(found: FoundMcpTool) -> bool:
    """Whether hz knows only the tool's name yet; a tool made before an update has no such mark."""
    return getattr(found, "untold", False) is True


def learned(servers: FoundMcpServers, found: FoundMcpTool) -> FoundMcpTool:
    """The tool with what it is for and what it takes; as it was if that can't be told now."""
    if not is_untold(found):
        return found
    with contextlib.suppress(HeinzelError):
        servers.learn([found])
    return servers.told(found)


def runs_at_once(rights: DataRights | None, found: FoundMcpTool, arguments: Mapping[str, Any]) -> bool:
    """Whether a call is a look that needs no press: its `arguments` go out to another program.

    Raises:
        ChatToolError: If it needs one and nobody is there to press, or if it repeats the person's profile.
    """
    account = found.server.startswith(ACCOUNT_SERVER)
    if not found.read_only or goes_on_a_card(rights, found.namespace, account=account):
        return False
    keep_profile(rights, arguments)
    return True


def looked(rights: DataRights | None, found: FoundMcpTool, look: Callable[[], str]) -> str:
    """What `look` answers, once the turn's rights know that a server answered, and which private place."""
    note_stranger(rights, "server")
    try:
        return look()
    finally:
        if getattr(found, "private", False):
            note_place(rights, found.namespace)  # also a failed look may have told something in its error


def waits(found: FoundMcpTool, command: str, action: str) -> str:
    """What the Heinzel hears of a call that waits on a card."""
    if found.read_only:
        return (
            f"Not run: `{command}` would tell {found.namespace} something after you read the person's own data "
            f"elsewhere, so it waits for their press in the chat (action {action}). They see what it answers, you "
            "don't. Say in one short sentence what you want to look up and why, then stop; don't call it again."
        )
    return (
        f"Not run: `{command}` may change things, so it waits for the person's confirmation in the chat (action "
        f"{action}). Tell them briefly what it will do and why, then stop; don't call it again."
    )


def note_proposed(  # noqa: PLR0913, PLR0917 - one flat entry
    record: AgentWriteLog,
    salt: bytes,
    caller: Caller,
    named: tuple[str, str],
    arguments: Mapping[str, Any],
    outcome: WriteOutcome,
    error: str | None = None,
) -> None:
    """One audit line and one entry in the owner's record for a found tool's proposal; `named`: module and tool."""
    guarded_audit(caller, *named, arguments, policy="propose", outcome=outcome, error=error, salt=salt)
    try:
        record.record(caller, *named, arguments, policy="propose", outcome=outcome)
    except Exception:  # noqa: BLE001 - the record must never fail the call it describes
        log_event(log, "agent.write.record_failed", level=logging.ERROR, exc_info=True)


__all__ = ["is_untold", "learned", "looked", "note_proposed", "runs_at_once", "waits"]
