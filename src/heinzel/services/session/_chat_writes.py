"""The write side of a chat turn's tool policy: the write budget, the audit line and the owner's record (ADR 0162).

Every write an agent asks for, in a Heinzel's chat or over MCP, is decided by the operation's own marker
(`write_policy`), counted against one write budget per kernel (`write_budget`) and leaves one audit line and one entry
in the owner's record (`note_write`). `agent_write` is the MCP head's entry for an outside agent.

`heinzel.kernel.session._chat_tools` stays the published path: every function keeps it as its `__module__`, and
setting a historical name there (a test's `monkeypatch`) reaches this module. Services never import the kernel, so
the published path hands in the kernel's operation shape (`Exposed`) when it loads this module.
"""

import json
import logging
import shlex
import weakref
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic_core import to_jsonable_python

from heinzel.services import _resident
from heinzel.services.ai._callers import WriteBudget, audit_write
from heinzel.services.core._browser import BROWSER_MODULE
from heinzel.services.core._logging import log_event
from heinzel.services.session import _tool_presentation
from heinzel.spec._agent_write_policy import AgentWriteLog, AgentWrites, Caller, WriteOutcome, agent_writes
from heinzel.spec._errors import HeinzelError
from heinzel.spec._head_exposure import command_words
from heinzel.spec._kernel_view import KernelView

if TYPE_CHECKING:
    Exposed = Any
    """The kernel's `Exposed`: an operation as a head sees it (handed in by the published path at load)."""

_PUBLISHED_MODULE = "heinzel.kernel.session._chat_tools"
KERNEL_NAMES = ("Exposed",)
"""What the published path hands in from the kernel, which a service may not import."""

log = logging.getLogger(_PUBLISHED_MODULE)


def command_line(item: Exposed, arguments: Mapping[str, Any]) -> str:
    """The call with each argument by its name, for the log; `whole_command` is what a person can type."""
    return _tool_presentation.command_words(item.path, arguments, dumps=json.dumps, quote=shlex.quote)


def write_log(kernel: KernelView) -> AgentWriteLog:
    """The owner's record of agents' writes, if a module keeps one; else one that records and allows nothing."""
    return kernel.resolve(AgentWriteLog) if kernel.provides(AgentWriteLog) else AgentWriteLog()


def write_policy(kernel: KernelView, item: Exposed, arguments: Mapping[str, Any]) -> AgentWrites:
    """The operation's policy for this call, with the owner's word on a plugin's direct writes."""
    record, operation = item.record, item.operation
    builtin = record.origin.builtin
    allowed = builtin or write_log(kernel).acknowledged(record.origin.distribution, record.qualname, operation.name)
    return agent_writes(operation, arguments, builtin=builtin, acknowledged=allowed)


def guarded_audit(  # noqa: PLR0913 - one flat audit line
    caller: Caller,
    module: str,
    name: str,
    arguments: Mapping[str, Any],
    *,
    policy: AgentWrites,
    outcome: WriteOutcome,
    error: str | None,
    salt: bytes,
) -> None:
    """`audit_write`, but a failing audit line never makes a write that ran look failed."""
    try:
        audit_write(caller, module, name, arguments, policy=policy, outcome=outcome, error=error, salt=salt)
    except Exception:  # noqa: BLE001 - the audit line must never fail or undo the write it describes
        log_event(log, "agent.write.audit_failed", level=logging.ERROR, exc_info=True)


def note_write(  # noqa: PLR0913 - one flat entry
    kernel: KernelView,
    caller: Caller,
    item: Exposed,
    arguments: Mapping[str, Any],
    *,
    policy: AgentWrites,
    outcome: WriteOutcome,
    error: str | None = None,
) -> None:
    """One audit line and one entry in the owner's record for a write an agent asked for."""
    module, name = item.record.qualname, item.operation.name
    record = write_log(kernel)
    try:
        salt = record.salt()
    except Exception:  # noqa: BLE001 - an unreadable salt must not stop the audit line
        salt = AgentWriteLog().salt()
    guarded_audit(caller, module, name, arguments, policy=policy, outcome=outcome, error=error, salt=salt)
    try:
        record.record(caller, module, name, arguments, policy=policy, outcome=outcome)
    except Exception:  # noqa: BLE001 - the record must never fail or undo the write it describes
        log_event(log, "agent.write.record_failed", level=logging.ERROR, exc_info=True)


_budgets: "weakref.WeakKeyDictionary[KernelView, WriteBudget]" = weakref.WeakKeyDictionary()


def write_budget(kernel: KernelView) -> WriteBudget:
    """The one count of agents' direct writes in this process, shared by every path of this kernel."""
    return _budgets.setdefault(kernel, WriteBudget())


def agent_write(kernel: KernelView, item: Exposed, arguments: Mapping[str, Any], caller: Caller) -> AgentWrites:
    """Decide and account one write an outside agent asks for over MCP; the caller then runs it under `calling`.

    `approve` cannot wait for the person here (no chat holds the proposal), so it is refused with the command the
    person can run. `direct` and `propose` run (ADR 0162), within the caller's write budget.

    Raises:
        HeinzelError: If the operation is `never` or `approve` for agents, or the write budget is used up.
    """
    policy = write_policy(kernel, item, arguments)
    if policy in {"never", "approve"}:
        note_write(kernel, caller, item, arguments, policy=policy, outcome="refused")
        if policy == "never":
            msg = f"`{item.name}` is the person's own to do; no agent may call it"
            raise HeinzelError(msg)
        jsonable = to_jsonable_python(dict(arguments), fallback=str)
        command = _tool_presentation.runnable_command(command_words(item.path), item.parameters, jsonable)
        msg = (
            f"Not run: `{item.name}` needs the person's approval. Ask them to run it themselves if they want it: "
            f"{command}"
        )
        raise HeinzelError(msg)
    if item.record.qualname == BROWSER_MODULE:
        return policy  # the browser's own limits count its inputs, as on the in-process path
    try:
        write_budget(kernel).take(caller)
    except HeinzelError:
        note_write(kernel, caller, item, arguments, policy=policy, outcome="over-budget")
        raise
    return policy


_resident.publish(globals(), _PUBLISHED_MODULE)

__all__ = [
    "agent_write",
    "command_line",
    "guarded_audit",
    "note_write",
    "write_budget",
    "write_log",
    "write_policy",
]
