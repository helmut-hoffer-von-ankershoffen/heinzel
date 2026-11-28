"""Who calls an operation, at run time: the caller's context variable, the write budget and the audit line (ADR 0162).

The caller is set by the head that authenticated the call, read from a context variable and injected by type. It is
never built from arguments, and an operation asking for it without one is refused. The declarations live in
`heinzel.spec._agent_write_policy`; `heinzel.kernel.ai._agent_writes` re-exports both under the published path.
"""

import contextlib
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Mapping
from contextvars import ContextVar
from typing import Any

from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._agent_write_policy import (
    ATTENDED,
    PROCESS_SALT,
    UNATTENDED,
    AgentWrites,
    Caller,
    WriteOutcome,
    arguments_digest,
    target_of,
)
from heinzel.spec._errors import HeinzelError

_PUBLISHED_MODULE = "heinzel.kernel.ai._agent_writes"

audit = get_logger("agent.audit")

caller_variable: ContextVar[Caller | None] = ContextVar("hz_caller", default=None)
"""The caller a trusted head established for this context; read only through the functions below."""


@contextlib.contextmanager
def calling(caller: Caller | None) -> Generator[None]:
    """Scope the caller a trusted head established; None clears an inherited one.

    Yields:
        Nothing; the previous caller is restored afterwards.
    """
    token = caller_variable.set(caller)
    try:
        yield
    finally:
        caller_variable.reset(token)


def current_caller() -> Caller:
    """The caller of this call.

    Raises:
        HeinzelError: If no head established one; there is no fallback to the person.
    """
    caller = caller_variable.get()
    if caller is None:
        msg = "This operation needs to know who calls it, and this call path does not say"
        raise HeinzelError(msg)
    return caller


def caller_or_none() -> Caller | None:
    """The caller if a head established one; for audit lines, never for a decision."""
    return caller_variable.get()


class WriteBudget:
    """Counts the direct writes of each agent caller in this process and refuses past the budget."""

    __module__ = _PUBLISHED_MODULE

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start empty; `clock` is injected by tests."""
        self._clock = clock
        self._lock = threading.Lock()
        self._writes: dict[str, deque[float]] = {}

    def take(self, caller: Caller) -> None:
        """Count one direct write of `caller`.

        Raises:
            HeinzelError: If the caller's budget for the minute or the day is used up; nothing was counted.
        """
        budget = ATTENDED if caller.attended else UNATTENDED
        now = self._clock()
        with self._lock:
            writes = self._writes.setdefault(str(caller), deque())
            while writes and now - writes[0] >= 86400:  # noqa: PLR2004 - seconds of a day
                writes.popleft()
            last_minute = sum(1 for moment in writes if now - moment < 60)  # noqa: PLR2004 - seconds of a minute
            if last_minute >= budget.minute or len(writes) >= budget.day:
                span = "minute" if last_minute >= budget.minute else "day"
                msg = (
                    f"This agent used its write budget for the {span} "
                    f"({budget.minute} a minute, {budget.day} a day); the person can make the change themselves"
                )
                raise HeinzelError(msg)
            writes.append(now)


def audit_write(  # noqa: PLR0913 - one flat audit line
    caller: Caller | None,
    module: str,
    operation: str,
    arguments: Mapping[str, Any],
    *,
    policy: AgentWrites,
    outcome: WriteOutcome,
    error: str | None = None,
    salt: bytes = PROCESS_SALT,
) -> None:
    """One `agent.write` line for every write an agent asked for, on every path; arguments only as a digest."""
    log_event(
        audit,
        "agent.write",
        level=logging.INFO if outcome in {"ran", "proposed"} else logging.WARNING,
        caller=str(caller) if caller else "unknown",
        attended=caller.attended if caller else None,
        # `module` is a log record's own attribute (the source file's), so the fields say whose it is.
        write_module=module,
        write_operation=operation,
        target=target_of(arguments),
        arguments=arguments_digest(arguments, salt),
        policy=policy,
        outcome=outcome,
        error=error,
    )


for _function in (calling, current_caller, caller_or_none, audit_write):
    _function.__module__ = _PUBLISHED_MODULE
del _function
