"""How new an answer is, and what the stream says of the Heinzels: both by the numbers of `_heinzel_news` (ADR 0255).

A page keeps answers for a while, and two of them can come in the wrong order. So each says in a header up to which
change it surely is. For a read that is the number from before it began, for what is told meanwhile may be missing in
it. For a press it is the last number the press itself told: once the page has heard that one, nothing is left to read.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import logging
import time
from contextvars import copy_context
from typing import TYPE_CHECKING, Final

from starlette.datastructures import MutableHeaders

from heinzel.heads._exposure import exposed
from heinzel.kernel import CurrentUser, HeinzelError
from heinzel.kernel._logging import log_event
from heinzel.services.core import _heinzel_news as told

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.types import ASGIApp, Message, Receive, Scope, Send

    from heinzel.kernel._head_view import HeadKernel
    from heinzel.kernel._lets import OperationLet

HEADER: Final = "X-Heinzel-News"
PATH: Final = ("heinzel", "news")
"""The operation that says how the Heinzels stand that changed since a number."""

BEFORE_MS: Final = 60_000
"""So far back a new page is told: its first reads may have begun before a change and come after it."""

log = logging.getLogger(__name__)


def news_root(kernel: "HeadKernel") -> "Path":
    """The folder whose Heinzels these are."""
    return kernel.resolve(CurrentUser).directory.parent


class NewsHeader:
    """The ASGI layer that puts the number on every answer to somebody who is signed in."""

    def __init__(self, app: "ASGIApp", *, root: "Path") -> None:
        """Serve `app`; `root` is where the numbers are."""
        self.app, self._root = app, root

    async def __call__(self, scope: "Scope", receive: "Receive", send: "Send") -> None:
        """Pass everything on, with one header more."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        number = told.number(self._root)
        state, press = scope.setdefault("state", {}), scope["method"] not in {"GET", "HEAD"}
        with told.told_here() as heard:

            async def numbered(message: "Message") -> None:
                # The check of the token writes into the state who asks; a picture's key may not hear of the Heinzels.
                if message["type"] == "http.response.start" and state.get("auth") in {"session", "device"}:
                    MutableHeaders(scope=message)[HEADER] = str(heard[-1].number if press and heard else number)
                await send(message)

            await self.app(scope, receive, numbered)


class StreamNews:
    """What one stream says of the Heinzels: what the one who opened it may read, and nothing else."""

    def __init__(self, kernel: "HeadKernel") -> None:
        """Remember who asks: the stream goes on long after the request was let in."""
        self.root = news_root(kernel)
        self._kernel, self._asker = kernel, copy_context()
        self._news = next((each.operation for each in exposed(kernel, "web") if each.path == PATH), None)

    def since(self, number: int | None) -> tuple[int, str] | None:
        """The number of now and the event for it: what was told after `number`, or what was just before without one.

        A new page says no number. It hears how those stand that changed in the last minute, and from which number on
        this is all there was (`since`): its first answers may be from before, and come later than this.
        None when nothing can be said now; what was missed is in the next one.
        """
        if self._news is None:
            return None
        try:
            if number is None:
                return self._begins(self._news)
            news = self._asker.run(self._kernel.invoke, self._news, since=number)
        except (HeinzelError, OSError) as exc:
            log_event(log, "web.news.unread", level=logging.WARNING, error_type=type(exc).__name__)
            return None
        # `mark` is what a page from before these news reads: it only looks whether it is another one.
        return news.number, f'{{"mark":"{news.number}",{news.model_dump_json()[1:]}'

    def _begins(self, asks: "OperationLet") -> tuple[int, str]:
        """The first event of a new page; the number alone where nobody can say what was just before."""
        now, early = told.number(self.root), max(1, time.time_ns() // 1_000_000 - BEFORE_MS)
        try:
            if now > early:
                # The numbers began less than a minute ago: then all there is came since.
                asked = early if told.since(self.root, early) is not None else 0
                news = self._asker.run(self._kernel.invoke, asks, since=asked)
                if not news.all:
                    found = news.model_dump_json()[1:]
                    return news.number, f'{{"mark":"{news.number}","since":{early},{found}'
        except (HeinzelError, OSError) as exc:
            log_event(log, "web.news.unread", level=logging.WARNING, error_type=type(exc).__name__)
        return now, f'{{"mark":"{now}","number":{now}}}'


__all__ = ["HEADER", "NewsHeader", "StreamNews", "news_root"]
