"""Text of a log record that can always be written.

A file of its own: a published hz that finishes its update loads it beside the logging module it already has.
"""

import logging
import traceback
from types import TracebackType

from heinzel.services.core._error_kind import kind_of

type ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]


class MessageFormatter(logging.Formatter):
    """The message alone, for a terminal; and a traceback that can always be written and repeats no words.

    An error's own words may be somebody else's (`_error_kind`), and so may those of the errors it came from. Python's
    own text has them. It also looks for a missing module in the folder of its package, and fails when that is gone
    too, while an update replaces hz's files: raised out of a log call, that ended the thread that wanted to say so.
    """

    def formatException(self, ei: ExcInfo) -> str:  # noqa: N802 - the standard library's name
        """The lines the error went through, and its kind."""
        error = ei[1]
        return "" if error is None else "".join(traceback.format_tb(ei[2])) + kind_of(error)
