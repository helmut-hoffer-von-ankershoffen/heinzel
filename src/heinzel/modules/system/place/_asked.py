"""What hz remembers of its questions to the map online, so that it asks little (ADR 0251).

One small private file beside the places, in the cache folder: when the last question went out, whether the service
failed, and the answers to names somebody typed. The answer about a point a device measured lies with that point
(`_kept`) and goes with it, so nothing here tells where anybody was.
"""

__lazy_modules__ = ["heinzel.modules.system.place._kept"]

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, ConfigDict, Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.place._answer import Answer, Point, Question, key_of
from heinzel.modules.system.place._kept import alone, write
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._model import BaseModel

logger = logging.getLogger(__name__)

APART: Final = timedelta(seconds=1.2)
"""Between two questions of all hz of this user, whichever program asks: never more than one a second."""
POINTS_APART: Final = timedelta(minutes=10)
"""Between two questions about points: a phone on a journey must not ask all the way."""
PAUSE: Final = timedelta(hours=1)
"""After a failure, and after a question that nobody saw the end of."""
_NONE_LASTS: Final = timedelta(days=30)
"""How long hz believes that there is no such town."""
_NAMES: Final = 50
_NO_LOCK: Final = "no lock, so no question"


class Asked(BaseModel):
    """The file."""

    model_config = ConfigDict(extra="ignore")

    last: AwareDatetime | None = None
    last_point: AwareDatetime | None = None
    failed: AwareDatetime | None = None
    failed_by: str = ""
    """The address that failed; another one may be asked at once."""
    tries: dict[str, AwareDatetime] = Field(default_factory=dict[str, AwareDatetime])
    """Questions under way, by whose they are, never what they ask of a device."""
    names: dict[str, Answer] = Field(default_factory=dict[str, Answer])
    point: Answer | None = None
    """The answer about the point that is set by hand now."""

    def failing(self, service: str, now: datetime) -> bool:
        """Whether this service failed within the hour."""
        return self.failed_by == service and _within(self.failed, now, PAUSE)

    def waits(self, whose: str, service: str, now: datetime) -> bool:
        """Whether nothing may be asked for `whose` now: the service failed, or a try is under way."""
        return self.failing(service, now) or _within(self.tries.get(whose), now, PAUSE)


class AskedFile:
    """The file and its rules. Where it can't be read or written hz asks nothing, for then it can't hold them."""

    def __init__(self, cache: Path) -> None:
        """Keep it under `cache`."""
        self.path = cache / "place" / "online.json"

    def read(self) -> Asked:
        """What it says; nothing when it isn't there or can't be read."""
        try:
            return self._read()
        except OSError:
            return Asked()

    def _read(self) -> Asked:
        """What it says, to write it over. One that is there and can't be opened is an error: then nobody asks."""
        try:
            return Asked.model_validate_json(self.path.read_bytes())
        except (FileNotFoundError, ValidationError):
            return Asked()

    def answer(self, question: Question, now: datetime) -> Answer | None:
        """What the service said to a name or point that is set by hand; None when it is still to be asked."""
        asked = self.read()
        if not isinstance(question, str):
            return asked.point if asked.point is not None and asked.point.holds_at(question) else None
        known = asked.names.get(key_of(question))
        return known if known is not None and (known.town or now - known.at < _NONE_LASTS) else None

    def waits(self, whose: str, service: str, now: datetime) -> bool:
        """Whether nothing may be asked for `whose` now."""
        return self.read().waits(whose, service, now)

    def turn(self, whose: str, service: str, now: datetime, *, point: bool) -> float | None:
        """Take the next turn: the seconds until this question may go out, or None when it may not."""
        try:
            with alone(self.path, _NO_LOCK):
                asked = self._read()
                if asked.waits(whose, service, now) or (point and _within(asked.last_point, now, POINTS_APART)):
                    return None
                last = asked.last if asked.last is not None and asked.last - now < PAUSE else None
                turn = now if last is None else max(now, last + APART)
                asked.last = turn
                asked.last_point = now if point else asked.last_point
                asked.tries = {key: at for key, at in asked.tries.items() if _within(at, now, PAUSE)} | {whose: now}
                write(self.path, asked)
                return (turn - now).total_seconds()
        except (HeinzelError, OSError) as exc:
            log_event(logger, "place.online.turn", level=logging.WARNING, outcome="error", error=broke(exc))
            return None

    def failed(self, whose: str, service: str, now: datetime) -> None:
        """The service did not answer: nobody asks it for an hour."""

        def change(asked: Asked) -> None:
            asked.failed, asked.failed_by = now, service

        self._change(whose, change)

    def dropped(self, whose: str) -> None:
        """The question did not go out after all."""
        self._change(whose, lambda _asked: None)

    def answered(self, whose: str, question: Question | None = None, answer: Answer | None = None) -> None:
        """The service answered. The answer to a `question` that is set by hand is kept here."""

        def change(asked: Asked) -> None:
            asked.failed, asked.failed_by = None, ""
            if isinstance(question, str) and answer is not None:
                asked.names.pop(key_of(question), None)
                asked.names = dict([*asked.names.items(), (key_of(question), answer)][-_NAMES:])
            elif question is not None:
                asked.point = answer

        self._change(whose, change)

    def forget_the_point(self, unless: Point | None) -> None:
        """Forget what was said of a point once set by hand, when another one or none is set now."""
        known = self.read().point
        if known is None or (unless is not None and known.holds_at(unless)):
            return

        def change(asked: Asked) -> None:
            asked.point = None

        self._change("", change)

    def _change(self, whose: str, change: Callable[[Asked], None]) -> None:
        """Change the file while nobody else does; the try of `whose` is over."""
        try:
            with alone(self.path, _NO_LOCK):
                asked = self._read()
                asked.tries.pop(whose, None)
                change(asked)
                write(self.path, asked)
        except (HeinzelError, OSError) as exc:
            log_event(logger, "place.online.keep", level=logging.WARNING, outcome="error", error=broke(exc))


def _within(at: datetime | None, now: datetime, time: timedelta) -> bool:
    """Whether that was less than `time` ago; a clock that was put back holds nothing up."""
    return at is not None and abs(now - at) < time
