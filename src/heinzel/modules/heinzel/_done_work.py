"""The commands and sub-Heinzels of a Heinzel, at work and ended, from the first day on (ADR 0242).

What a command was and how it ended is in its folder, later in `kept` (`_command_kept`); a sub-Heinzel is in the
journal (`_helper_record`). Nothing is written down here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_kept",
    "heinzel.modules.heinzel._command_words",
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_hidden",
]

from collections import deque
from datetime import UTC, datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel import _helper_record as helpers
from heinzel.modules.heinzel._command_kept import opened as open_output
from heinzel.modules.heinzel._command_words import plain
from heinzel.modules.heinzel._done_answers import Answers, looks_for, short
from heinzel.modules.heinzel._done_hidden import HIDDEN, hidden, in_a_key
from heinzel.modules.heinzel._done_models import LONGEST, DoneWork, DoneWorkOpened, DoneWorks

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from typing import IO

    from heinzel.modules.heinzel._command_models import Command, Ended, State
    from heinzel.modules.heinzel._commands import Commands, Known
    from heinzel.modules.heinzel._helper_record import Helper
    from heinzel.modules.heinzel._session_crud import SessionCrud

PIECE: Final = 30
_LINES: Final = 400
"""So many lines of an output are opened at once, the last ones first."""
_NEWEST: Final = 3
"""So many are looked at for the one line that says what a command does now."""
_LONG_LINE: Final = 4_000
_READ: Final = 8 * _LONG_LINE
"""So many bytes of a line are looked at; what stands behind the letters shown is enough to know a key by."""
_BEGINS: Final = b"-----BEGIN"
_HOW: Final[dict[str, "State"]] = {
    "time": "ended-by-hz",
    "too-much": "ended-by-hz",
    "full": "ended-by-hz",
    "stopped": "stopped",
    "retired": "stopped",
    "moved": "stopped",
    "off": "stopped",
    "offline": "stopped",
    "restarted": "cut-off",
}


def state_of(ended: "Ended | None") -> "State":
    """How a command stands, in one word."""
    if ended is None:
        return "running"
    return _HOW.get(ended.how, "done" if ended.well else "failed")


class Works:
    """What one Heinzel has started beside its answers."""

    def __init__(self, crud: "SessionCrud", session: str, state_dir: Path, hands: "Commands | None") -> None:
        """`hands`: its commands; None where Heinzels run none."""
        self._crud, self._session, self._hands = crud, session, hands
        helpers.known(crud.repository, state_dir, session)  # one that was lost is written down as that
        events = crud.repository.control_read(session).events
        self._answers = Answers(crud, session, events)
        self._helpers = helpers.helpers_in(events, session)
        self._on = helpers.steps(events)
        self.commands: list[Known] = [] if hands is None else [*hands.all(), *hands.old()]
        """All of its commands, also those that ended long ago."""

    def page(self, *, before: str = "", words: str = "") -> DoneWorks:
        """A piece of the list, the newest end first, and all that is at work.

        Raises:
            HeinzelError: If `before` is no place in it.
        """
        place = _place(before)
        rows = [*map(self._command, self.commands), *map(self._helper, self._helpers.values())]
        if words.strip():
            holds = looks_for(words)
            rows = [row for row in rows if holds(self._words(row))]
        over = sorted((row for row in rows if row.ended is not None), key=_by_end, reverse=True)
        fitting = (row for row in over if place is None or _by_end(row) < place)
        found = list(islice(fitting, PIECE + 1))
        piece = found[:PIECE]
        return DoneWorks(
            works=piece,
            running=sorted((row for row in rows if row.ended is None), key=lambda row: row.started, reverse=True)
            if not before
            else [],
            before=f"{_by_end(piece[-1])[0].isoformat()} {piece[-1].id}" if len(found) > PIECE else "",
        )

    def _words(self, row: DoneWork) -> str:
        why = row.why
        line = next((each.about.command for each in self.commands if each.about.id == row.id), "")
        helper = self._helpers.get(row.id)
        said = [line, row.name, row.words, why.asked if why else "", why.job if why else "", row.model]
        return hidden("\n".join([*said, *([helper.task, helper.answer] if helper is not None else [])]))

    def _command(self, known: "Known") -> DoneWork:
        about, ended = known.about, known.ended
        end = datetime.fromtimestamp(ended.at, UTC) if ended is not None else None
        words = ended.words() if ended is not None else self._newest(about)
        return DoneWork(
            id=about.id,
            kind="command",
            name=hidden(about.name),
            state=state_of(ended),
            words=words,
            started=about.started,
            ended=end,
            seconds=ended.seconds if ended is not None else _since(about.started),
            background=None if known.is_old() else known.later,
            why=self._answers.of(about.turn) if about.turn else None,
        )

    def _newest(self, about: "Command") -> str:
        if self._hands is None:
            return ""
        return short(newest_line(self._hands.printed(about)))

    def _helper(self, helper: "Helper") -> DoneWork:
        return DoneWork(
            id=helper.id,
            kind="helper",
            name=hidden(helper.name),
            state=helper.state,  # type: ignore[arg-type] # pyright: ignore[reportArgumentType] - the journal's own words
            words=helper.words,
            started=helper.started,
            ended=helper.ended,
            seconds=(helper.ended - helper.started).total_seconds() if helper.ended else _since(helper.started),
            background=not helper.wait,
            why=self._answers.of(helper.turn) if helper.turn else None,
            model=helper.model,
            effort=helper.effort,
            cost_usd=helper.cost_usd,
            billing=helper.billing,
        )

    def opened(self, which: str, until: int = 0) -> DoneWorkOpened:
        """What one of them said. `until`: the lines before this one; 0: the last ones there are.

        Raises:
            HeinzelError: If this Heinzel has no such one.
        """
        if (helper := self._helpers.get(which)) is not None:
            text = helpers.whole(self._crud.repository, helper)
            clean, task = hidden(text), hidden(helper.task)
            return DoneWorkOpened(
                id=which,
                name=hidden(helper.name),
                running=helper.ended is None,
                line=task,
                text=clean[:LONGEST],
                whole=len(clean) <= LONGEST,
                outside=helper.outside,
                hidden=clean != text or task != helper.task,
            )
        known = next((each for each in self.commands if each.about.id == which), None)
        if known is None or self._hands is None:
            msg = "This Heinzel has no such command or sub-Heinzel"
            raise HeinzelError(msg)
        text, first = last_lines(self._hands.printed(known.about), until)
        clean, line = hidden(text), hidden(known.about.command)
        return DoneWorkOpened(
            id=which,
            name=hidden(known.about.name),
            running=known.ended is None,
            line=line,
            folder=known.about.folder,
            text=clean,
            first=first,
            whole=True,
            outside=known.about.outside > 0,
            hidden=HIDDEN in clean or line != known.about.command,
        )


def last_lines(place: Path, until: int = 0, *, most: int = _LINES) -> tuple[str, int]:
    """At most `most` lines of an output that end before line `until`, or at its end; and the number of the first.

    Keys are taken out of each line before anything is cut, also of a key that begins above the first line shown.
    """
    kept, taken = deque[bytes | None](), 0
    first, in_key = 1, False
    try:
        with open_output(place) as file:
            for number, (raw, key) in enumerate(_lines(file), 1):
                if until and number >= until:
                    break
                in_key = in_key and (key is not None or in_a_key(plain(raw)))
                line = None if in_key else raw
                in_key = in_key if key is None else key
                kept.append(line)
                taken += _length(line)
                while len(kept) > most or (taken > LONGEST and len(kept) > 1):
                    taken -= _length(kept.popleft())
                    first += 1
    except (OSError, EOFError):
        return "", 1
    return "\n".join(map(_masked, kept)), first


def newest_line(place: Path) -> str:
    """The last line of an output that is not empty, without keys."""
    text, _first = last_lines(place, most=_NEWEST)
    return next((line for line in reversed(text.splitlines()) if line.strip()), "")


def _lines(file: "IO[bytes]") -> "Iterator[tuple[bytes, bool | None]]":
    """The lines of an output; of a very long one only its beginning, for more is never shown.

    Yields:
        Each without its end; and whether a key begins in it that goes on, or None if none begins or ends there.
    """
    while raw := file.readline(_READ):
        rest, key = raw, _goes_on(raw)
        while len(rest) == _READ and not rest.endswith(b"\n"):
            before, rest = rest, file.readline(_READ)
            later = _goes_on(before[-len(_BEGINS) :] + rest)
            key = key if later is None else later
        yield raw.rstrip(b"\n"), key


def _goes_on(piece: bytes) -> bool | None:
    begins, ends = piece.rfind(_BEGINS), piece.rfind(b"-----END")
    return None if begins == ends else begins > ends


def _length(line: bytes | None) -> int:
    return min(len(line), _LONG_LINE) + 1 if line is not None else len(HIDDEN) + 1


def _masked(raw: bytes | None) -> str:
    """A line without keys, cut to what is shown; None stands for one inside a key."""
    if raw is None:
        return HIDDEN
    line = hidden(plain(raw))
    return line if len(line) <= _LONG_LINE else f"{line[:_LONG_LINE]}…"


def failed_of(commands: "Iterable[Known]") -> "list[tuple[Command, bool]]":
    """Each command, and whether it failed: neither one that is still at work nor one its person stopped did."""
    return [(each.about, state_of(each.ended) in {"failed", "ended-by-hz", "cut-off"}) for each in commands]


def _since(started: datetime) -> float:
    return max(0.0, (datetime.now(UTC) - started) / timedelta(seconds=1))


def _by_end(row: DoneWork) -> tuple[datetime, str]:
    return row.ended or row.started, row.id


def _place(before: str) -> tuple[datetime, str] | None:
    if not before:
        return None
    at, _, which = before.partition(" ")
    try:
        return datetime.fromisoformat(at), which
    except ValueError:
        msg = "hz doesn't know this place in the list"
        raise HeinzelError(msg) from None


__all__ = ["PIECE", "Works", "failed_of", "last_lines", "newest_line", "state_of"]
