"""All that log records say, for a test that looks for what must never be logged."""

import logging
from collections.abc import Iterable

# A clock reading or a thread's or process's number says nothing, and by chance holds any short number:
# relativeCreated 60938.794 holds "38.7".
_SAY_NOTHING = frozenset(
    {"asctime", "created", "msecs", "relativeCreated", "thread", "threadName", "process", "processName", "taskName"}
)


def all_said(records: Iterable[logging.LogRecord]) -> str:
    """The message, its arguments, every other field and the exception with its causes."""
    parts = []
    for record in records:
        parts.append(record.getMessage())
        parts.append(str({name: value for name, value in vars(record).items() if name not in _SAY_NOTHING}))
        if record.exc_info:
            parts.append(logging.Formatter().formatException(record.exc_info))
    return "\n".join(parts)
