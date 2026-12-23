"""Text of a log record that can always be written.

A file of its own: a published hz that finishes its update loads it beside the logging module it already has.
"""

import logging
import traceback
from types import TracebackType

type ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]


class MessageFormatter(logging.Formatter):
    """The message alone, for a terminal; and a traceback that can always be written.

    For a module that is missing Python looks into the folder of its package, and fails when that is gone too: while
    an update replaces hz's files. Raised out of a log call, that ended the thread that only wanted to say so.
    """

    def formatException(self, ei: ExcInfo) -> str:  # noqa: N802 - the standard library's name
        """The traceback; without its hints where they can't be had."""
        try:
            return super().formatException(ei)
        except Exception:  # noqa: BLE001 - whatever stops the hints, the error itself is what counts
            kind, error, trace = ei
            return f"{''.join(traceback.format_tb(trace))}{'error' if kind is None else kind.__name__}: {error}"
