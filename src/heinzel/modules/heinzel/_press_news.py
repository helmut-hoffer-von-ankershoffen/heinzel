"""What one press has changed, whole, in its own answer: a window that pressed need not ask for any of it.

A card in one Heinzel's chat changes another one, and an Undo there too. So the answer has the row of each that was
changed, wherever its page or its figure stands.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._news_rows"]

import contextlib
import logging
from typing import TYPE_CHECKING

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._news_rows import news_since
from heinzel.services.core import _heinzel_news as told
from heinzel.services.core._logging import get_logger, log_event

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from heinzel import Kernel
    from heinzel.modules.heinzel._news_models import HeinzelNews
    from heinzel.modules.heinzel._session_crud import SessionCrud

log = get_logger("news")


@contextlib.contextmanager
def changed_by_this(kernel: "Kernel", crud: "SessionCrud") -> "Generator[Callable[..., HeinzelNews | None]]":
    """Do the work of a press in here.

    Yields:
        What tells, once it is done, how every Heinzel stands that it changed, and those that are named. None when that
        can't be read: the press is done all the same, and the window asks for the news itself.
    """
    before = told.number(kernel.resolve(CurrentUser).directory.parent)
    with told.told_here() as heard:

        def news(*named: str | None) -> "HeinzelNews | None":
            changed = [*named, *(word.session for word in heard)]
            try:
                return news_since(kernel, crud, before, only=[each for each in dict.fromkeys(changed) if each])
            except (HeinzelError, OSError, ValueError) as exc:
                log_event(log, "heinzel.news.unread", level=logging.WARNING, error_type=type(exc).__name__)
                return None

        yield news


__all__ = ["changed_by_this"]
