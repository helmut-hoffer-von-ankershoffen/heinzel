"""The search of the service the person chose, such as Brave Search: the bound `web-search` adapter (ADR 0226).

hz decides before each search whether it may go out: the service has its key, the month has one left, and the person's
limits in dollars hold it. It is written down before it is sent, and taken back only when the service said that it did
not search. What the plugin says in an error is never repeated: a stranger's service could put the key or its own
orders there.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._page_address",
]

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Final, cast

from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._key_limit import LimitReachedError, first_of_month
from heinzel.modules.heinzel._page_address import page_address
from heinzel.modules.heinzel._search_source import (
    MOST_FOUND,
    MOST_TITLE,
    NOTHING_MORE,
    Found,
    SearchFailedError,
    Wish,
    one_line,
)
from heinzel.services.core._error_kind import broke
from heinzel.spec._web_search import BILLED, SearchFault, SearchService, WebResult, WebSearchError

if TYPE_CHECKING:
    from heinzel.modules.heinzel._key_limit import Asked, KeyLimit
    from heinzel.modules.heinzel._search_count import SearchCount
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.spec._web_search import WebSearchSource

logger = logging.getLogger(__name__)

SECONDS: Final = 20.0
"""How long one search may take; the AI's own search is the other way then."""
MOST_TEXT: Final = 400
MOST_PASSAGES: Final = 12
MOST_PASSAGE: Final = 2_500
_WHY: Final[dict[SearchFault, str]] = {
    "no-key": "it has no key yet",
    "key-refused": "it did not take your key",
    "not-in-plan": "your plan there does not include this search",
    "refused": "it refused this search",
    "used-up": "your searches there are used up for this month",
    "too-often": "it was asked too often just now",
    "no-answer": "it does not answer now",
}
"""Half a sentence for each fault, after the name of the service."""
_SILENT: Final = "no-answer"
_LASTING: Final[frozenset[SearchFault]] = frozenset({"no-key", "key-refused", "not-in-plan", "refused", "used-up"})
"""What the next search of the same answer would hear again."""


def standing_of(source: "WebSearchSource") -> SearchService:
    """What the service says of itself; one that can't say it has no key.

    Its name comes from a plugin, so it stands on one line.
    """
    try:
        said = SearchService.model_validate(source.adapter.service(), from_attributes=True)
    except Exception as exc:  # noqa: BLE001 - isolate plugins: the AI's own search is there
        log_event(logger, "heinzel.search.service_silent", level=logging.WARNING, service=source.name, error=broke(exc))
        return SearchService(name=source.name[:60], key="missing")
    return said.model_copy(update={"name": one_line(said.name, 60) or source.name[:60]})


def taken(results: object) -> list[Found]:
    """What the service returned, held to its shape and in words anybody can see; each page once.

    Raises:
        WebSearchError: If nothing of it is a result: that is no empty web.
    """
    found, broken = dict[str, Found](), not isinstance(results, list)
    for each in cast("list[object]", results) if isinstance(results, list) else ():
        try:
            result = WebResult.model_validate(each, from_attributes=True)
            there = page_address(result.address)
        except ValueError:  # pydantic's is one too
            broken = True
            continue
        passages = (one_line(passage, MOST_PASSAGE) for passage in result.passages[:MOST_PASSAGES])
        found.setdefault(
            there,
            Found(
                one_line(result.title, MOST_TITLE),
                there,
                one_line(result.age, 40),
                one_line(result.text, MOST_TEXT),
                tuple(filter(None, passages)),
            ),
        )
    if broken and not found:
        raise WebSearchError(_SILENT)
    return list(found.values())[:MOST_FOUND]


def asked(source: "WebSearchSource", words: str, wish: Wish) -> list[Found]:
    """The plugin's answer, or its error; one that takes too long is left behind.

    Raises:
        WebSearchError: If it took too long.
    """
    back = list[list[Found] | Exception]()

    def run() -> None:
        try:
            since = wish.since.isoformat() if wish.since else ""
            results = source.adapter.search(
                words, MOST_FOUND, (wish.country or "").upper(), (wish.language or "").lower(), since
            )
            back.append(taken(results))
        except Exception as exc:  # noqa: BLE001 - raised again below, on the thread that waits
            back.append(exc)

    worker = threading.Thread(target=run, daemon=True, name="hz-web-search")
    worker.start()
    worker.join(SECONDS)
    if not back:
        raise WebSearchError(_SILENT)
    if isinstance(answer := back[0], Exception):
        raise answer
    return answer


def fault_of(
    source: "WebSearchSource", words: str, wish: Wish = NOTHING_MORE
) -> tuple[list[Found], SearchFault | None]:
    """Ask once: what was found, or why nothing was, by a code hz knows."""
    try:
        return asked(source, words, wish), None
    except WebSearchError as exc:
        return [], exc.fault if exc.fault in _WHY else _SILENT
    except Exception as exc:  # noqa: BLE001 - the plugin's own words may repeat the key or the service's
        log_event(logger, "heinzel.search.failed", level=logging.WARNING, service=source.name, error=broke(exc))
        return [], _SILENT


class ServiceSearch:
    """One turn's way to the person's own search service."""

    def __init__(
        self,
        source: "WebSearchSource",
        count: "SearchCount",
        most: Callable[[], int],
        limit: "KeyLimit",
        meter: "TurnMeter",
    ) -> None:
        """`most`: how often hz may ask it in a month, read anew each time; `limit`: the person's limits in dollars."""
        self._source, self._count, self._most, self._limit, self._meter = source, count, most, limit, meter
        self.standing = standing_of(source)

    @property
    def goes_to(self) -> str:
        """Who gets the words."""
        return self.standing.name

    def search(self, words: str, wish: Wish = NOTHING_MORE) -> list[Found]:
        """Ask the service once.

        Raises:
            SearchFailedError: If it did not search, or may not.
        """
        fault: SearchFault = "no-key"
        if self.standing.key == "missing":
            raise self._failed(fault)
        month, name, usd = first_of_month(), self._source.name, self.standing.usd_each
        if not self._count.ask(month, name, most := self._most()):
            msg = f"{self.goes_to}: your {most:,} searches of this month are used up"
            raise SearchFailedError(msg, lasting=True)
        try:
            written = self._limit.ask(usd) if usd else None
        except LimitReachedError as exc:
            self._count.back(month, name)
            msg = f"{self.goes_to}: {exc}"
            raise SearchFailedError(msg, lasting=True) from None
        found, why = fault_of(self._source, words, wish)
        if why is None:
            self._bill(written, usd)
            return found
        if why in BILLED:
            self._bill(written, usd)
        else:
            self._bill(written, 0)
            self._count.back(month, name)
        raise self._failed(why)

    def _bill(self, written: "Asked | None", usd: float) -> None:
        if written is not None:
            self._limit.paid(written, usd)
        if usd:
            self._meter.searched(self._source.name, usd)

    def _failed(self, fault: SearchFault) -> SearchFailedError:
        return SearchFailedError(f"{self.goes_to}: {_WHY[fault]}", lasting=fault in _LASTING)
