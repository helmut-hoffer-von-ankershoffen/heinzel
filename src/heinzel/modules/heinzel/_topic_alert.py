"""“Alert me when something new is written there”: hz shows it by itself, and no Heinzel is woken for it (ADR 0231).

Whether a Heinzel may bring up a screen for a topic is the person's word, which `_alerts` keeps and decides about each
time. Here stands only where to look for such words, so that a new message does not open the records of every Heinzel.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import theirs
from heinzel.services.core._durable_state import load
from heinzel.services.core._private_control import private_write
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._alert_models import AlertRight
    from heinzel.modules.heinzel._change_models import Author
    from heinzel.modules.heinzel._message_models import HeinzelMessage

_KEY: Final = "topic:"
_LINES: Final = {
    "": (
        (
            "Alerts for #{topic} are on{sound}: what is new comes up on your screen{when}. "
            "[Take it back](/heinzel/{session}?open=alerts)"
        ),
        "Alerts for #{topic} are off.",
        ", until {until} also in your quiet hours",
        "; in your quiet hours it waits",
        ", with a sound",
    ),
    "German": (
        (
            "Alarm für #{topic} ist an{sound}: Neues dort kommt auf den Bildschirm{when}. "
            "[Zurücknehmen](/heinzel/{session}?open=alerts)"
        ),
        "Alarm für #{topic} ist aus.",
        ", bis {until} auch in deinen Ruhezeiten",
        "; in deinen Ruhezeiten wartet es",
        ", mit Ton",
    ),
}
"""hz's own words above an answer that began or ended an alert, so that a wish it got wrong is seen at once."""


def alert_line(session: str, topic: str, language: str, right: "AlertRight | None") -> str:
    """What hz says above the answer; the link leads to the list where the person takes it back. None: it is off."""
    begun, over, awake, waits, loud = _LINES.get(language, _LINES[""])
    if right is None:
        return over.format(topic=topic)
    until = f"{theirs(right.awake_until):%H:%M}" if right.awake_until is not None else ""
    when = "" if right.at_night else awake.format(until=until) if until else waits
    return begun.format(topic=topic, session=session, when=when, sound=loud if right.with_sound else "")


class Askers(BaseModel):
    """The Heinzels that were asked for such an alert at some time; it says nothing about a right."""

    heinzels: list[str] = Field(default_factory=list[str])


class TopicAlerts:
    """The topics with an alert, for whoever is signed in."""

    def __init__(self, kernel: "Kernel", now: Callable[[str], str]) -> None:
        """`now`: what a topic is called today, for two may have become one."""
        self._kernel, self._now = kernel, now

    @property
    def _port(self) -> Alerts:
        return Alerts(self._kernel, self._kernel.resolve(SessionCrud))

    @property
    def _file(self) -> Any:  # noqa: ANN401 - a path
        return NoteBook(self._kernel).own / "topic-alerts.json"

    def _askers(self) -> list[str]:
        return load(self._file, "the list of who alerts to topics", Askers.model_validate_json, Askers).heinzels

    def _keys(self, session: str) -> dict[str, str]:
        """The keys of what stands, each with the topic's name of today; none of a retired Heinzel."""
        with contextlib.suppress(HeinzelError, OSError):
            keys = [each.key for each in self._port.allowed(session) if each.key.startswith(_KEY)]
            return {key: self._now(key.removeprefix(_KEY)) for key in keys}
        return {}

    def of(self, session: str) -> list[str]:
        """The topics one Heinzel alerts its person to."""
        return list(dict.fromkeys(self._keys(session).values())) if session in self._askers() else []

    def all(self) -> list[tuple[str, str]]:
        """Each topic with the Heinzel in whose name hz alerts."""
        return [(topic, session) for session in self._askers() for topic in self.of(session)]

    def begin(  # noqa: PLR0913 - what makes it the person's own word
        self,
        session: str,
        topic: str,
        *,
        watched: bool,
        stranger: bool,
        asks_now: bool,
        author: "Author",
        with_sound: bool | None = None,
    ) -> None:
        """Keep the person's word for this topic. `asks_now`: the message they have just typed asks for it.

        `with_sound`: whether they want a sound with it; None: as it is.

        Raises:
            HeinzelError: If it is not their own.
        """
        mine = {"watched": watched, "stranger": stranger, "asks_now": asks_now}
        self._port.allow(session, _KEY + topic, f"New in #{topic}", **mine, with_sound=with_sound, author=author)
        with NoteBook(self._kernel).writing():
            if session not in (askers := self._askers()):
                private_write(self._file, Askers(heinzels=[*askers, session]).model_dump_json())

    def right(self, session: str, topic: str) -> "AlertRight | None":
        """The person's word for this topic as it stands now."""
        keys = [key for key, called in self._keys(session).items() if called == topic]
        return next((each for each in self._port.allowed(session) if each.key in keys[-1:]), None)

    def end(self, session: str, topic: str, author: "Author") -> None:
        """Take it back, if it stands."""
        for key, called in self._keys(session).items() if session in self._askers() else ():
            if called == topic:
                self._port.end(session, key, author)

    def show(self, message: "HeinzelMessage", closed: str) -> bool:
        """Bring a new message up where the person asked for that; False when it needs a notice instead.

        `closed`: what stands there in place of words that may repeat private data.
        """
        into = {*map(self._now, message.topics)}
        for session in self._askers() if message.by is not None else ():
            for key, topic in self._keys(session).items():
                if topic not in into or message.by is None:
                    continue
                words = message.text if message.mark is None else closed
                with contextlib.suppress(HeinzelError):  # a tag that is no place in hz
                    done = self._port.alert(
                        session,
                        title=f"#{topic}",
                        line=words,
                        opens=_KEY + topic,
                        key=key,
                        at=message.at,
                        writer=message.by.name if message.mark is None else None,
                    )
                    if done not in {"no right", "too old"}:
                        return True
        return False


__all__ = ["TopicAlerts", "alert_line"]
