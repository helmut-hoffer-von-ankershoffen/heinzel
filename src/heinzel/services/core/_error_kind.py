"""An error told without its words, which may be somebody else's: an address, a title, a vendor's whole answer.

A file of its own: a published hz that has replaced its files still holds its old logging module in memory, which lacks
these names (`tests/unit/cross_version_imports_test.py`). So what it may load then takes them from here.
"""

import copy
import logging
import re
from typing import cast, override

ROOT = "heinzel"
_MODULE = re.compile(r"[A-Za-z_][\w.]{0,199}")
"""A module's name, and nothing else an error may carry in its place."""


def broke(error: BaseException) -> str:
    """What a log says of `error`: its kind and where it broke, never its words.

    `AttributeError at heinzel_x._service:148, in y.render:28`: the last line of hz or of a plugin it went through, and
    the innermost one when that is somebody else's. An import that failed names the module, which is nobody's word; a
    group is its first error; only the kind is left of one that was never raised.
    """
    if isinstance(error, BaseExceptionGroup):
        group = cast("BaseExceptionGroup[BaseException]", error)
        return f"{broke(group.exceptions[0])} (first of {len(group.exceptions)})"
    kind, own, inner, trace = kind_of(error), "", "", error.__traceback__
    while trace is not None:
        module = str(trace.tb_frame.f_globals.get("__name__", ""))
        if _MODULE.fullmatch(module) and not module.startswith("importlib"):
            inner = f"{module}:{trace.tb_lineno}"
            own = inner if module.partition(".")[0].partition("_")[0] == ROOT else own
        trace = trace.tb_next
    places = [f"at {own}"] if own else []
    if inner and inner != own:
        places.append(f"in {inner}")
    return " ".join([kind, ", ".join(places)]) if places else kind


def kind_of(error: BaseException) -> str:
    """The kind of `error`, and the module that could not be imported."""
    missing = _module(error) if isinstance(error, ImportError) else ""
    return f"{type(error).__name__} ({missing})" if missing else type(error).__name__


def _module(error: ImportError) -> str:
    """What could not be imported, as Python itself names it: `y.markup`; empty when it does not say."""
    parts = [part for part in (error.name, getattr(error, "name_from", None)) if isinstance(part, str)]
    named = ".".join(parts)
    return named if _MODULE.fullmatch(named) else ""


class WordlessErrors(logging.Filter):
    """Passes every record on, one with an exception without the exception's words: for loggers that aren't hz's own."""

    @override
    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        """`record`, or a copy of it that says the kind of error and where instead of a traceback."""
        error = record.exc_info[1] if record.exc_info else None
        if error is None:
            return True
        said, text = copy.copy(record), record.getMessage().rstrip()
        if record.name == "asyncio":  # its further lines, and what follows a bracket, show the task, its error included
            text = re.split(r"[\n<(]", text)[0].rstrip()
        said.msg, said.args = f"{text} ({broke(error)})", None
        said.exc_info = said.exc_text = None
        return said


wordless_errors = WordlessErrors()
"""The one to add to a logger or handler; adding it twice adds it once."""
