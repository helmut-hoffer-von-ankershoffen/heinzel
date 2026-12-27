"""What goes along with a tool's call, and who is offered which tool, for the one tool policy.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import logging
from collections import Counter
from collections.abc import Sequence
from typing import Any

from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.session._chat_services import FoundMcpTool
from heinzel.spec._agent_models import ChatToolSet
from heinzel.spec._chat_tool_contracts import SERVER, ChatToolError
from heinzel.spec._errors import HeinzelError
from heinzel.spec._private_data import DataRights, data_of
from heinzel.spec._run_changes import FromRun, Seal
from heinzel.spec._text import redact_emails

audit = get_logger("mcp.found")


def of_run(run: FromRun | None) -> dict[str, Any]:
    """`run` for a proposal; a turn in a chat names none, so an older gate in memory hears nothing new of it."""
    return {"run": run} if run is not None else {}


def sealed(salt: bytes, stamp: str, offer: str = "") -> dict[str, Any]:
    """What binds a call to the server and the tool the person said yes to; nothing where there was no such yes."""
    return {"same": Seal(salt, stamp, offer)} if stamp else {}


def unmistakable(listed: Sequence[FoundMcpTool]) -> list[FoundMcpTool]:
    """The tools a Heinzel can tell apart: hz's own namespace is no found server's, two of one name are refused."""
    named, kept = Counter(found.title.lower() for found in listed), list[FoundMcpTool]()
    for found in listed:
        if found.namespace.lower() == SERVER or named[found.title.lower()] > 1:
            log_event(audit, "mcp.found.refused", level=logging.WARNING, tool=found.title, reason="name collision")
        else:
            kept.append(found)
    return kept


def nobody_to_ask(run: FromRun | None, refused: HeinzelError) -> None:
    """End a run's call that only the person may make: nobody is there to run a line hz could give them.

    Raises:
        ChatToolError: If it is a run's; what a text put into the call stands nowhere in it.
    """
    if run is not None:
        msg = f"Not run: {refused}"
        raise ChatToolError(redact_emails(msg)) from refused


def offered(operation: Any, tools: ChatToolSet, rights: DataRights | None) -> bool:  # noqa: ANN401 - an OperationLet
    """Whether a chat's agent is offered `operation`: a private one only for its kind, by the person's own Heinzel."""
    if rights is not None and data_of(operation) is not None:
        return bool(operation.agents != "never")
    return bool(not operation.private and (tools == "all" or operation.audience == "everyday"))


__all__ = ["nobody_to_ask", "of_run", "offered", "sealed", "unmistakable"]
