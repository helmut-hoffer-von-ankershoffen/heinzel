"""Whether a stranger's words in a turn can be private to the person: a mail can, a page of the web can't (ADR 0249).

A widget's own words are hidden on a locked device when they may repeat something private. A stranger's words come from
many places. Those of the open web, and those of a plugin that hz itself knows to be private or not, hide nothing. What
came over a server, an open page, another Heinzel, or from where hz can't tell, may be a mail.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._turn_mark",
]

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Final, cast

from heinzel.modules.heinzel._artifact_models import Page
from heinzel.modules.heinzel._artifact_reading import Reading
from heinzel.modules.heinzel._data_journal import STRANGER
from heinzel.modules.heinzel._turn_mark import is_named

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._artifact_pages import Made, Word
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRights

_OPEN: Final = frozenset({"web", "plugin"})
_UNKNOWN: Final = "heard"
_CALLS: Final = frozenset({"interactive.tool", "interactive.skill-tool"})
_BY_ITSELF: Final = "itself"
_SILENT: Final = frozenset({"wake_me"})
"""Its answer may repeat what was written after a reading, and it marks the turn without a note of whose words."""


def _called(name: str) -> str:
    """A tool as it is called, from how the turn's activity names it: `hz:a-b` is `mcp__hz__a_b`."""
    source, _, label = name.rpartition(":")
    label = label.replace("-", "_")
    return f"mcp__hz__{label}" if source == "hz" else label if source == "mcp" else name


def strangers_from(events: "Iterable[SessionEvent]", turn: str, of_a_plugin: Callable[[str], bool]) -> frozenset[str]:
    """Where the words from outside in `turn` came from, by the chat's journal; “heard” when hz can't tell.

    What it heard of earlier turns may come from anywhere the chat ever heard: all of that counts then. A tool nobody
    has named is marked `tool`; it is a plugin's when each such tool of its turn is one's.
    """
    found, called = set[tuple[str | None, str]](), dict[str | None, set[str]]()
    for event in events:
        if event.kind == STRANGER:
            found.add((event.turn, str(event.data.get("where") or _UNKNOWN)))
        elif event.kind in _CALLS:
            name = _called(str(event.data.get("tool")))
            if name in _SILENT:
                found.add((event.turn, _BY_ITSELF))
            elif not is_named(name):
                called.setdefault(event.turn, set()).add(name)
    here = {each for each in found if each[0] == turn}
    if (turn, _UNKNOWN) in here:
        here = {each for each in found if each[1] != _UNKNOWN}
        if not here:
            return frozenset({_UNKNOWN})
    return frozenset(
        "plugin" if where == "tool" and (names := called.get(each)) and all(map(of_a_plugin, names)) else where
        for each, where in here
    )


class OpenWords:
    """What the widgets' tool knows of the strangers' words in its turn; made for one turn."""

    def __init__(self, kernel: "Kernel | None", crud: "SessionCrud", session: str, rights: "DataRights | None") -> None:
        """Keep whose turn it is."""
        self._kernel, self._crud, self._session, self._rights = kernel, crud, session, rights
        self._own = set[str]()
        """Where the words came from that this tool itself brought into the turn; the journal has no note of them."""

    def _of_a_plugin(self, name: str) -> bool:
        return self._kernel is not None and Reading(self._kernel, self._crud, self._session).is_of_a_plugin(name)

    def _noted(self) -> frozenset[str]:
        told: object = getattr(self._rights, "strangers_from", None)
        found: object = told(self._of_a_plugin) if callable(told) else frozenset[str]()
        return cast("frozenset[str]", found) if isinstance(found, frozenset) else frozenset({_UNKNOWN})

    def begin(self, word: "Word") -> None:
        """Before the tool does anything: a mark that nobody accounts for stays one hz can't tell."""
        if word.marked is not False and not self._own and not self._noted():
            self._own.add(_UNKNOWN)

    def asks_a_plugin(self, tools: Iterable[str]) -> bool:
        """Whether one of these is a plugin's; its words are in the turn from now on."""
        if not any(map(self._of_a_plugin, tools)):
            return False
        self._own.add("plugin")
        return True

    def shown(self, *, clean: bool) -> None:
        """The turn hears the words of a widget that may repeat a stranger's; `clean`: hz noted that none is private."""
        self._own.add("plugin" if clean else _UNKNOWN)

    def none_private(self, word: "Word", made: "Made | None") -> bool:
        """Whether no stranger's words in the turn can be private, what the widget has just read included."""
        page = made.page if made is not None else None
        for value in page.data if isinstance(page, Page) else ():
            look = made.looks.get(value.name) if made is not None else None
            if look is not None and look.foreign:
                theirs = value.read is not None and self._of_a_plugin(value.read.tool)
                self._own.add("plugin" if theirs else _UNKNOWN)
        return word.marked is False or (bool(found := self._noted() | self._own) and found <= _OPEN)


__all__ = ["OpenWords", "strangers_from"]
