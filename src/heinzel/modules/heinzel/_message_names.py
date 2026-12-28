"""How one Heinzel names another: the name is the address, and more is said only when two have it (ADR 0217).

“Nele” is the Nele of this workspace. One of another workspace that has its name is “Nele on birch”, and two of one name
in one workspace are told apart by the end of their ids: “Nele [4F2K]”.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._message_road",
]

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._message_models import Address, HeinzelMessage
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._other_heinzels import Living, Others

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

EVERYBODY: Final = "all"
YOU: Final = "you"
_PERSON: Final = frozenset({"your person", "the person", "my person", "person", "user", "the user"})
_MARK: Final = 4


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def and_so_on(names: Iterable[str], word: str = "and") -> str:
    """Nele, Bruno and Ida."""
    said = list(names)
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} {word} {said[-1]}" if said else ""


class _Here(Others):
    """The living Heinzels of this workspace, by the names a turn may hear."""

    def addresses(self) -> list[Address]:
        """All but the one that asks."""
        return [Address(heinzel=each.session, name=self.heard_name(each)) for each in self.living()]

    def own(self) -> Living | None:
        """The one that asks."""
        return self.one(self._session)


class Names:
    """Everybody a Heinzel can write to in one turn, looked up once."""

    def __init__(self, crud: "SessionCrud", session: str, kernel: Kernel | None, *, hears_all: bool = True) -> None:
        """`hears_all`: the turn may hear a name that repeats private data (ADR 0193)."""
        self._here = _Here(JobJournal(crud), session, hears_all=hears_all)
        self._session, self._kernel, self._hears_all = session, kernel, hears_all
        self._all: list[Address] | None = None
        self._places = dict[tuple[str, str], Address]()
        self._called = dict[str, list[Address]]()
        """Those that have one name, however it is written."""
        self._own: str | None = None

    def everybody(self) -> list[Address]:
        """The others, those of this workspace first."""
        if self._all is None:
            self._all = [*self._here.addresses(), *self.far()]
            self._places = {each.place: each for each in self._all}
            for each in self._places.values():
                self._called.setdefault(_plain(each.name), []).append(each)
        return self._all

    def far(self) -> Sequence[Address]:
        """Those of the other workspaces."""
        kernel = self._kernel
        if kernel is None or not kernel.provides(MessageRoad):
            return ()
        road = kernel.resolve(MessageRoad)
        return [*road.there(), *road.who_wrote(self._session, hears_all=self._hears_all)]

    def here(self) -> list[Address]:
        """The others of this workspace."""
        return [each for each in self.everybody() if each.here]

    def paused(self, those: Iterable[Address]) -> list[Address]:
        """Those of them whose jobs their person has all paused: what others want done there waits, too."""
        kernel = self._kernel
        far = kernel.resolve(Between).neighbours() if kernel is not None and kernel.provides(Between) else []
        runs = {(each.connection, each.id): [job.runs == "paused" for job in each.jobs] for each in far}
        for each in those:
            if each.here and (one := self._here.one(each.heinzel)) is not None:
                runs[each.place] = [job.paused for job in one.jobs]
        return [each for each in those if (jobs := runs.get(each.place)) and all(jobs)]

    @property
    def kernel(self) -> Kernel | None:
        """The hz they live in; None in a test of the names alone."""
        return self._kernel

    @property
    def me(self) -> Address:
        """The one whose turn it is."""
        if self._own is None:
            living = self._here.own()
            self._own = living.name if living is not None else ""
        return Address(heinzel=self._session, name=self._own)

    def of(self, one: Address | None) -> str:
        """How the others name it now; as it was called then when it is gone. None is the person."""
        if one is None:
            return "your person"
        if one.place == ("", self._session):
            return YOU
        self.everybody()
        if (now := self._places.get(one.place)) is None:
            return f"{one.name or 'a Heinzel'} (not there any more)"
        same = [each for each in self._called[_plain(now.name)] if each.place != now.place]
        if any(each.workspace == now.workspace for each in same):
            named = f"{now.name} [{now.heinzel[-_MARK:]}]"
        else:
            named = now.name
        return f"{named} on {now.workspace_name}" if same and not now.here else named

    def wrote(self, message: HeinzelMessage) -> str:
        """Who wrote it. Of the person's words from another computer hz knows only what that one says."""
        if message.by is not None or not message.written_in:
            return self.of(message.by)
        there = next((e.workspace_name for e in self.everybody() if e.workspace == message.written_in), "")
        return f"{there or 'another computer'} says: your person"

    def called(self) -> list[str]:
        """The names a message can have on its envelope, those elsewhere with their workspace."""
        return [
            self.of(each) if each.here or not each.workspace_name else f"{each.name} on {each.workspace_name}"
            for each in self.everybody()
        ]

    def find(self, wanted: Sequence[str]) -> list[Address]:
        """Those the names mean; “all” is everybody here and where the person shares everything.

        Raises:
            HeinzelError: If nobody is called so; the text is for the model.
        """
        if any(_plain(each) == EVERYBODY for each in wanted):
            kernel = self._kernel
            far = kernel.resolve(MessageRoad).crew() if kernel is not None and kernel.provides(MessageRoad) else ()
            if not (everybody := [*self.here(), *far]):
                msg = "There is no other Heinzel here"
                raise HeinzelError(msg)
            return everybody
        by_name = {_plain(f"{each.name} on {each.workspace_name}"): each for each in self.everybody() if not each.here}
        by_name |= {_plain(self.of(each)): each for each in reversed(self.everybody())}
        found = list[Address]()
        for name in wanted:
            if (one := by_name.get(_plain(name))) is None:
                raise HeinzelError(self._unknown(name))
            found.append(one)
        return found

    def _unknown(self, name: str) -> str:
        if _plain(name) in _PERSON:
            return "Your person reads what you answer here; a message is for another Heinzel"
        if _plain(name) in {YOU, _plain(self.me.name)}:
            return "That is you yourself"
        same = [each for each in self.everybody() if _plain(each.name) == _plain(name)]
        if same:
            return f"More than one is called {name}: {and_so_on(map(self.of, same))}. Write which one"
        there = and_so_on(self.called()) or "nobody else"
        return f"No Heinzel is called “{name}”; there is {there}"


__all__ = ["EVERYBODY", "YOU", "Names", "and_so_on"]
