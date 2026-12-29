"""The web app's notice stream: server-sent events under `/api`, behind the same token as every call (ADR 0041).

`EventSource` can't send an `Authorization` header, and a token in the URL would land in the access log and the
browser's history, so the app reads this stream with `fetch` and the Bearer header like any other call; no ticket,
no cookie, nothing new to steal. CSP `connect-src 'self'` covers it.

Every stream sends an event `changed` when the list of notices changed, for the app's list. A stream opened with
`?popups=true`, by a tab that may show desktop notifications, also tells the `Notifications` service every few
seconds that it shows them, so the daemon holds back, and sends each due notice once as an event `notice`, which the
app pops up and acknowledges (`POST /api/system/notify/ack`). A tab that can't pop up claims nothing, so the daemon
still does. An event `update` says that what the windows show of updates changed (`AutoUpdater.facts`), and comes once
at the start of every stream: as long as the page hears from its stream it need not ask for that every two seconds.

An event `heinzels` says how the Heinzels stand that changed, wherever that was: in a chat, on a phone, at a terminal,
by another Heinzel (ADR 0255). It comes at once for a change in this process and within a quarter of a second for one
of another, and says no more than the one who opened the stream may read. `?since=N` gives at the start what was told
after N; without it the first event has the number alone.

The three go at their own pace, so that none waits for another, and there is a ping whenever nothing was said for two
seconds. A stream ends after a few minutes, says `again` so that the page opens the next one at once, and thus a closed
tab never holds a connection for long. When `hz ui serve` stops or restarts, every stream ends at once (`Stopping`), so
the server doesn't wait for it.
"""

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncGenerator, Callable
from typing import TYPE_CHECKING, Annotated, Final

from fastapi import FastAPI, Query, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from heinzel.heads._kit import NOTICE_STREAM
from heinzel.heads.web._news_header import StreamNews
from heinzel.heads.web._shutdown import Stopping
from heinzel.kernel import Notifications
from heinzel.services.core._heinzel_news import Ear

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


PATH = NOTICE_STREAM
"""Under the notify module's own path, so no operation's endpoint can take it."""
POLL_SECONDS = 2.0
FACTS_SECONDS = 1.0
"""How often a stream looks whether the update facts changed: a countdown shows within two seconds."""
PING_SECONDS = 2.0
"""A page takes a stream as dead that says nothing for six seconds, and opens another one (`stream.ts`)."""
GATHER_SECONDS = 0.03
"""One press writes several records: their news go together."""
LIFETIME_SECONDS = 300.0
_LISTEN_SECONDS = 60.0
_HELD: Final = 64
"""How many events wait for a page that reads slowly, before whoever makes them waits, too."""
_NOTHING = object()


def add_stream(
    app: FastAPI,
    kernel: "_head_view.HeadKernel",
    stopping: Stopping | None = None,
    clock: Callable[[], float] = time.monotonic,
    facts: Callable[[], object] | None = None,
) -> None:
    """Add the stream to the web head's API app if a module provides `Notifications`; the app's middleware guards it.

    Args:
        app: The web head's API app.
        kernel: The kernel that may provide `Notifications`.
        stopping: Ends every open stream when the server stops; None where nothing stops it (a test's client).
        clock: Seconds, for the stream's lifetime.
        facts: What the windows show of updates, to compare; None sends no `update`, and the pages ask as they did.
    """
    stopping = stopping or Stopping()
    if not kernel.provides(Notifications):
        return

    @app.get(PATH, include_in_schema=False)
    async def stream(
        request: Request, popups: bool = False, once: bool = False, since: Annotated[int | None, Query(ge=0)] = None
    ) -> StreamingResponse:
        notifications, news = kernel.resolve(Notifications), StreamNews(kernel)  # here, where it is known who asks
        events = (
            _once(notifications, news, popups=popups, since=since)
            if once
            else _events(
                request,
                notifications,
                popups=popups,
                clock=clock,
                stopping=stopping,
                facts=facts,
                news=news,
                since=since,
            )
        )
        return StreamingResponse(events, media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


async def _once(
    notifications: Notifications, news: StreamNews, *, popups: bool, since: int | None
) -> AsyncGenerator[str]:
    """What stands now, and the end.

    Yields:
        `changed`; with `popups`, the due notices; with `since`, what was told of the Heinzels after it.
    """
    yield "retry: 3000\n\n"
    async with contextlib.aclosing(_notices(notifications, popups=popups, once=True)) as notices:
        async for text in notices:
            yield text
    if since is not None and (now := await run_in_threadpool(news.since, since)) is not None:
        yield _event("heinzels", now[1])


async def _events(  # noqa: PLR0913 - all but the request and the service by keyword
    request: Request,
    notifications: Notifications,
    *,
    popups: bool,
    clock: Callable[[], float],
    stopping: Stopping,
    facts: Callable[[], object] | None = None,
    news: StreamNews | None = None,
    since: int | None = None,
) -> AsyncGenerator[str]:
    """The events of one stream, until it is old, its tab goes away or the server stops.

    Yields:
        `changed` when the visible list changes; `update` and `heinzels` at the start and when something changes; with
        `popups`, each due notice once as `notice`; a ping whenever nothing else was said for a while.
    """
    yield "retry: 3000\n\n"
    line = asyncio.Queue[str | Exception | None](_HELD)
    sources = [_notices(notifications, popups=popups)]
    sources += [_facts(facts)] if facts is not None else []
    sources += [_heinzels(news, since)] if news is not None else []
    started = clock()
    with stopping.watch() as stopped:
        pouring = [asyncio.create_task(_pour(source, line)) for source in sources]
        pouring.append(asyncio.create_task(_end(stopped, line)))
        try:
            while not stopped.is_set():
                try:
                    said = await asyncio.wait_for(line.get(), PING_SECONDS)
                except TimeoutError:
                    said = ": ping\n\n"
                if said is None:
                    return
                if isinstance(said, Exception):
                    raise said
                yield said
                if await request.is_disconnected():
                    return
                if clock() - started > LIFETIME_SECONDS:
                    yield _event("again", "{}")
                    return
        finally:
            for task in pouring:
                task.cancel()


async def _pour(source: AsyncGenerator[str], line: "asyncio.Queue[str | Exception | None]") -> None:
    """Everything one source says goes into the line; what breaks it ends the stream, and the page opens another."""
    try:
        async with contextlib.aclosing(source):
            async for text in source:
                await line.put(text)
    except Exception as exc:  # noqa: BLE001 - raised by the stream as it is
        await line.put(exc)


async def _end(stopped: asyncio.Event, line: "asyncio.Queue[str | Exception | None]") -> None:
    await stopped.wait()
    await line.put(None)


async def _notices(notifications: Notifications, *, popups: bool, once: bool = False) -> AsyncGenerator[str]:
    sent: set[str] = set()
    visible: tuple[str, ...] | None = None
    while True:
        if popups:
            await run_in_threadpool(notifications.watched)
        due = await run_in_threadpool(notifications.due) if popups else []
        recent = await run_in_threadpool(notifications.recent, 200)
        for notice in due:
            if notice.id not in sent:
                sent.add(notice.id)
                yield _event("notice", notice.model_dump_json())
        current = tuple(notice.id for notice in recent)
        if current != visible:
            visible = current
            yield _event("changed", json.dumps({"latest": recent[0].id if recent else None}))
        if once:
            return
        await asyncio.sleep(POLL_SECONDS)


async def _facts(facts: Callable[[], object]) -> AsyncGenerator[str]:
    told: object = _NOTHING
    while True:
        if (now := await run_in_threadpool(facts)) != told:
            told = now
            yield _event("update", "{}")
        await asyncio.sleep(FACTS_SECONDS)


async def _heinzels(news: StreamNews, since: int | None) -> AsyncGenerator[str]:
    with Ear(news.root) as ear:  # listens before the first look, so nothing falls in between
        told = since
        if (first := await run_in_threadpool(news.since, since)) is not None:
            told, text = first
            yield _event("heinzels", text)
        while True:
            if not await ear.wait(_LISTEN_SECONDS) or ear.heard == told:
                continue
            await asyncio.sleep(GATHER_SECONDS)
            if (now := await run_in_threadpool(news.since, told or 0)) is not None:
                told, text = now
                yield _event("heinzels", text)


def _event(name: str, data: str) -> str:
    """One server-sent event; `data` is JSON on one line, so it needs no splitting."""
    return f"event: {name}\ndata: {data}\n\n"
