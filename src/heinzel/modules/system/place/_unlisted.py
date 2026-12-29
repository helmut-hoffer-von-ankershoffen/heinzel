"""A place hz's own list has no town for: when the map online is asked, and when it is not (ADR 0251).

Whatever is asked is looked up again right before it goes out: a switch that went off meanwhile, a place that was
forgotten or a name that was changed asks nothing. A question never holds up an answer or a page. It goes out in the
background, and the next look knows the town. Only who has just typed a name waits for it, a few seconds.
"""

__lazy_modules__ = ["heinzel.modules.system.place._online"]

import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Final

from heinzel.modules.system.place._answer import Answer, OnlineTown, Point, Question, key_of, may_be_asked
from heinzel.modules.system.place._asked import AskedFile
from heinzel.modules.system.place._kept import WORKSPACE, Measured, PlaceFiles
from heinzel.modules.system.place._models import PlaceSettings
from heinzel.modules.system.place._online import NoAnswerError, ask
from heinzel.modules.system.place._towns import ROUGH, Towns
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)

BY_HAND: Final = "by hand"
"""What stands for the place set in the settings, where the others are devices or the workspace."""
PATIENCE: Final = 5.0
"""Seconds a person waits who has just typed a name."""
_POINT: Final = re.compile(r"\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*")
_ALWAYS: Final = "A point such as 38.72,-9.14 always works"
_under_way: dict[tuple[str, str], threading.Thread] = {}
_starting = threading.Lock()


def point_of(said: str) -> Point | None:
    """The point somebody typed, as “38.72,-9.14”; None for anything else."""
    if (found := _POINT.fullmatch(said)) is None:
        return None
    point = float(found[1]), float(found[2])
    return point if abs(point[0]) <= 90 and abs(point[1]) <= 180 else None  # noqa: PLR2004 - degrees


def in_the_background(ask_it: Callable[[], None]) -> threading.Thread:
    """Start it in a thread of its own; tests put their own way here."""
    thread = threading.Thread(target=ask_it, name="hz-town-online", daemon=True)
    thread.start()
    return thread


class Unlisted:
    """Asks for what the list doesn't have, and knows what was answered."""

    def __init__(
        self,
        files: PlaceFiles,
        asked: AskedFile,
        towns: Callable[[], Towns],
        settings: Callable[[], PlaceSettings | None],
        clock: Callable[[], datetime],
    ) -> None:
        """`settings`: as they stand now, or None while they can't be read. Then the switch may be off."""
        self._files, self._asked = files, asked
        self._towns, self._settings, self._clock = towns, settings, clock

    def by_hand(self, said: str) -> OnlineTown | None:
        """The town the map online has for what is set by hand, when it was asked."""
        answer = self._asked.answer(_question(said), self._clock())
        return answer.town if answer is not None else None

    def wonder(self, whose: str) -> threading.Thread | None:
        """Have it asked in the background, if it is to be asked at all; the next look knows the answer."""
        if (now := self._question_of(whose)) is None:
            return None
        key = str(self._asked.path), _try_of(whose, now[1])
        with _starting:
            if (thread := _under_way.get(key)) is not None and thread.is_alive():
                return thread
            if self._asked.waits(key[1], now[0], self._clock()):
                return None
            thread = _under_way[key] = in_the_background(lambda: self._ask(whose))
        return thread

    def wait_for_the_hand(self) -> None:
        """Ask for what was just set by hand and wait a little; a service that takes longer has not answered."""
        settings = self._settings()
        self._asked.forget_the_point(unless=point_of(settings.workspace) if settings is not None else None)
        question = self._question_of(BY_HAND)
        if question is None or (thread := self.wonder(BY_HAND)) is None:
            return
        thread.join(PATIENCE)
        if thread.is_alive():
            self._asked.failed(_try_of(BY_HAND, question[1]), question[0], self._clock())

    def why(self, said: str) -> str:
        """Why the town set by hand is not known, in words."""
        question, now = self._question_of(BY_HAND), self._clock()
        if question is None:
            nor = self._asked.answer(_question(said), now) is not None
            return f"hz doesn't find “{said}”{', and the map online has no such town' if nor else ''}. {_ALWAYS}"
        if self._asked.read().failing(question[0], now):
            return f"hz doesn't find “{said}”, and the map online didn't answer; hz asks again in an hour. {_ALWAYS}"
        return f"hz doesn't have “{said}” in its list and asks a map online. {_ALWAYS}"

    # The question itself ----------------------------------------------------------------------------------------------

    def _question_of(self, whose: str) -> tuple[str, Question] | None:
        """The address to ask and what, as things stand now; None when there is nothing to ask, or it may not be."""
        settings = self._settings()
        if settings is None or not settings.ask_online or not self._towns().there:
            return None
        if whose == BY_HAND:
            question = self._by_hand_unknown(settings.workspace.strip())
        else:
            question = self._measured_unknown(whose)
        return None if question is None else (settings.town_service, question)

    def _by_hand_unknown(self, said: str) -> Question | None:
        question = _question(said)
        if isinstance(question, str):
            listed = not may_be_asked(question) or self._towns().named(question) is not None
        else:
            listed = self._towns().at(question, 1000) is not None
        return None if listed or self._asked.answer(question, self._clock()) is not None else question

    def _measured_unknown(self, whose: str) -> Question | None:
        """The newest point of a device or of the workspace, while its person has “Know where I am” on."""
        known, switches = self._files.known(self._clock()), self._files.switches()
        fix: Measured | None = None
        if whose == WORKSPACE:
            fix = known.workspace if switches.wants_workspace(known.workspace_from) else None
        elif (device := known.devices.get(whose)) is not None and switches.wants(whose):
            fix = device.fix
        if fix is None or fix.answer is not None or fix.accuracy > ROUGH:
            return None
        return None if self._towns().at(fix.point, fix.accuracy) is not None else fix.point

    def _ask(self, whose: str) -> None:
        """One question, from its turn to its answer. Nothing it runs into reaches anybody."""
        try:
            if (now := self._question_of(whose)) is None:
                return
            service, question = now
            this = _try_of(whose, question)
            pause = self._asked.turn(this, service, self._clock(), point=not isinstance(question, str))
            if pause is None:
                return
            time.sleep(pause)
            if self._question_of(whose) != now:  # switched off, forgotten or changed meanwhile
                self._asked.dropped(this)
                return
            try:
                town = ask(service, question, self._towns().lies_in)
            except NoAnswerError as exc:
                self._asked.failed(this, service, self._clock())
                log_event(logger, "place.online.ask", level=logging.WARNING, outcome="error", error=broke(exc))
                return
            except Exception:
                self._asked.failed(this, service, self._clock())
                raise
            point = None if isinstance(question, str) else question
            answer = Answer(at=self._clock(), point=point, town=town)
            if whose == BY_HAND:
                self._asked.answered(this, question, answer)
                return
            self._asked.answered(this)
            with self._files.change(self._clock()) as known:
                known.answered(answer)
        except Exception as exc:  # noqa: BLE001 - the place then stays without a name
            log_event(logger, "place.online.broke", level=logging.WARNING, outcome="error", error=broke(exc))


def _question(said: str) -> Question:
    point = point_of(said)
    return said if point is None else (round(point[0], 2) + 0.0, round(point[1], 2) + 0.0)


def _try_of(whose: str, question: Question) -> str:
    """What one try is called. A name is its own, so that another one can be asked at once; a point is never told."""
    return f"name {key_of(question)}" if isinstance(question, str) else whose
