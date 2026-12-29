"""“For an hour”: a yes to read one kind of data in one chat, which ends by itself (ADR 0193).

Asked at each message whether it may read their mail, a person soon presses Always, which is more than they meant. The
hour is only for reading, only in this chat and only in answers to what its person wrote at the app. It never covers
a run, a wake, another Heinzel or a connected chat. A helper that such an answer waits for reads with that answer's
rights; one that goes on alone has none of the hour.

It is worth what stood there when the person was asked: the same AI, and no source that came later. It is looked up at
every read, so nothing in a turn holds a copy of it, and any newer word about this kind ends it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._goes_to",
    "heinzel.modules.heinzel._two_places",
]

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from pydantic import JsonValue

from heinzel import SessionEvent
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._connected_heard import passed_on
from heinzel.modules.heinzel._goes_to import company
from heinzel.modules.heinzel._two_places import theirs
from heinzel.spec._private_data import DATA_KINDS, DataKind

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
    from heinzel.modules.heinzel._user_chat import UserChatService

HOUR: Final = timedelta(hours=1)
_CLAUDE: Final = "claude-code"
"""What stands for the AI of a turn that no plugin runs."""


@dataclass(frozen=True, slots=True)
class Around:
    """What a yes for an hour is about beside the kind, as it is for one turn."""

    ai: str
    """What runs the turn."""
    to: str
    """The company that gets what is read: a plugin of the same name may be pointed at another one."""
    sources: Callable[[DataKind], list[str]]
    """The connectors that can serve a kind now, and the accounts it is read from when one reads several."""

    def kept(self, kind: DataKind) -> dict[str, JsonValue]:
        """What the question keeps of it, for the press."""
        return {"ai": self.ai, "to": self.to, "sources": [*self.sources(kind)]}


def around(kernel: "Kernel | None", plugin: "PluginTurnChoice | None") -> Around | None:
    """What stands around a turn that `plugin` runs; None without a kernel, and then no hour holds."""
    if kernel is None:
        return None

    def of(kind: DataKind) -> list[str]:
        from heinzel.modules.heinzel._job_sources import sources  # noqa: PLC0415 - only for a yes that ends

        found = sources(kernel, (kind,))
        read = [name for each in found for name in (each.provider, *each.beside, *each.accounts, *each.others)]
        return sorted({name for name in read if name})

    source = plugin.source if plugin is not None else None
    return Around(_CLAUDE if source is None else source.name, company(source), of)


def begun(asked: SessionEvent, now: datetime) -> dict[str, JsonValue]:
    """What the press on “For an hour” keeps: when it began and ends, and what the question was asked over."""
    kept: dict[str, JsonValue] = {name: asked.data[name] for name in ("ai", "to", "sources") if name in asked.data}
    return {**kept, "from": now.isoformat(), "until": (now + HOUR).isoformat()}


def _times(data: Mapping[str, Any]) -> tuple[datetime, datetime] | None:
    try:
        begins, ends = datetime.fromisoformat(data["from"]), datetime.fromisoformat(data["until"])
    except (KeyError, TypeError, ValueError):
        return None
    if begins.tzinfo is None or ends.tzinfo is None or not timedelta() < ends - begins <= HOUR:
        return None
    return begins, ends


def runs(data: Mapping[str, Any], now: datetime) -> bool:
    """Whether the hour in `data` runs at `now`; one that can't be read, or that begins later, does not."""
    times = _times(data)
    return times is not None and times[0] <= now < times[1]


def until(data: Mapping[str, Any]) -> datetime | None:
    """When the hour in `data` ends."""
    times = _times(data)
    return times[1] if times is not None else None


def hours(events: Iterable[SessionEvent], now: datetime) -> dict[DataKind, SessionEvent]:
    """The presses whose hour runs, by their kind: any newer word of the person about a kind ends the one before."""
    from heinzel.modules.heinzel._data_journal import ANSWERED, RETIRED, TAKEN_BACK  # noqa: PLC0415 - it needs this file

    found = dict[DataKind, SessionEvent]()
    for event in events:
        if event.kind == RETIRED:
            found.clear()
        elif event.kind in {ANSWERED, TAKEN_BACK}:
            said = event.data.get("kind")
            kind: DataKind | None = next((known for known in DATA_KINDS if known == said), None)
            if kind is None:
                continue
            found.pop(kind, None)
            if event.kind == ANSWERED and event.data.get("answer") == "hour":
                found[kind] = event
    return {kind: event for kind, event in found.items() if runs(event.data, now)}


def _typed(events: Sequence[SessionEvent], turn: str) -> bool:
    """Whether `turn` answers what its person wrote here: no page or text that was passed on, nothing from elsewhere."""
    start = next((each for each in events if each.kind == "interactive.started" and each.key == turn), None)
    key = f"message-{start.data.get('message_id')}" if start is not None else ""
    said = next((each for each in events if each.kind == "message.accepted" and each.key == key), None)
    return said is not None and not passed_on(said) and not came_through(said)


def covers(events: Sequence[SessionEvent], turn: str, kind: DataKind, about: Around | None, now: datetime) -> bool:
    """Whether an hour that runs covers `kind` in this `turn`, which its person watches at the app."""
    pressed = hours(events, now).get(kind)
    if pressed is None or about is None or not _typed(events, turn):
        return False
    named = pressed.data.get("sources")
    return (
        all((about.ai, about.to))
        and (pressed.data.get("ai"), pressed.data.get("to")) == (about.ai, about.to)
        and isinstance(named, list)
        and set(about.sources(kind)) <= {each for each in named if isinstance(each, str)}
    )


def clock_words(moment: datetime) -> str:
    """The time on the clock of the person who pressed, for they say it: 16:52."""
    return f"{theirs(moment):%H:%M}"


def rights_in_chat(  # noqa: PLR0913 - whose turn it is, and who is there
    chat: "UserChatService", session: str, turn: str, about: Around | None, *, attended: bool, in_chat: bool
) -> "TurnDataRights":
    """The rights of a chat's turn, which know what an hour depends on."""
    from heinzel.modules.heinzel._data_rights import TurnDataRights  # noqa: PLC0415 - it needs this file

    crud = chat._crud  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
    return TurnDataRights(
        chat.current,
        crud.repository,
        session,
        turn,
        attended=attended,
        in_chat=in_chat,
        about=about,
        clock=crud.clock,
    )
