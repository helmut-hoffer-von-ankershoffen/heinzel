"""What one press has changed, whole, in its own answer: a window that pressed need not ask for any of it.

A card in one Heinzel's chat changes another one, and an Undo there too. So the answer has the row of each that was
changed, wherever its page or its figure stands.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._news_rows"]

import contextlib
from typing import TYPE_CHECKING

from heinzel import CurrentUser
from heinzel.modules.heinzel._news_rows import news_since
from heinzel.services.core import _heinzel_news as told

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from heinzel import Kernel
    from heinzel.modules.heinzel._news_models import HeinzelNews
    from heinzel.modules.heinzel._session_crud import SessionCrud


@contextlib.contextmanager
def changed_by_this(kernel: "Kernel", crud: "SessionCrud") -> "Generator[Callable[..., HeinzelNews]]":
    """Do the work of a press in here.

    Yields:
        What tells, once it is done, how every Heinzel stands that it changed, and those that are named.
    """
    before = told.number(kernel.resolve(CurrentUser).directory.parent)
    with told.told_here() as heard:

        def news(*named: str | None) -> "HeinzelNews":
            changed = [*named, *(word.session for word in heard)]
            return news_since(kernel, crud, before, only=[each for each in dict.fromkeys(changed) if each])

        yield news


__all__ = ["changed_by_this"]
