"""What a Heinzel can do when it woke itself: what a run of a job can, and look who of the Heinzels is there (ADR 0206).

Looking tells names, times and what a run said that could read nothing. Whatever may repeat the person's data or a
stranger's words is left out, for nobody watches this turn. It changes no other Heinzel.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_tools",
    "heinzel.modules.heinzel._own_deeds",
]

import json
from functools import cached_property
from typing import Final, override

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._crew import Crew
from heinzel.modules.heinzel._crew_tools import About, Whom, elsewhere, looking
from heinzel.modules.heinzel._data_journal import of_a_connector
from heinzel.modules.heinzel._file_tools import RunFileTools
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_tools import NOT_IN_A_RUN, or_none
from heinzel.modules.heinzel._own_deeds import NAME as DEEDS
from heinzel.modules.heinzel._own_deeds import DeedsTool
from heinzel.modules.heinzel._todo_tools import NAME as TODO
from heinzel.modules.heinzel._todo_tools import TodoTool, TodoTurn

_LOOKS: Final = frozenset({"heinzel_list", "heinzel_read"})


class OwnRunTools(RunFileTools):
    """The tools of a turn that a Heinzel's own schedule began."""

    @cached_property
    def _todo(self) -> TodoTool | None:
        """Its checklist; None where the page can't be."""
        if (kernel := self._kernel) is None:
            return None
        name = str(self._name())
        turn = TodoTurn(
            self._session,
            by=lambda: NoteBy(heinzel=self._session, name=name, turn=self._turn or ""),
            mark=lambda: NoteMark(private=self._has_read_by_now(), strangers=self._heard_a_stranger()),
            hears=lambda _mark: self.heard(),
            refuses=lambda mark: NOT_IN_A_RUN if mark.private else "",
        )
        return or_none(lambda: TodoTool(kernel, turn))

    @cached_property
    def _deeds(self) -> DeedsTool | None:
        """What it did, for a look back on a day or a week; without private names also here."""
        if (kernel := self._kernel) is None:
            return None
        return DeedsTool(kernel, self._journal.crud, self._session, talks=False)

    def _has_read_by_now(self) -> list[str]:
        """The kinds of private data in this turn, and `place` for a connector of the person's Claude account."""
        asked = of_a_connector(self._journal.crud.repository.control_read(self._session).events, self._turn or "")
        return sorted([*self.unread.read(), *(["place"] if asked else [])])

    @override
    def notes_for(self, said: str) -> str:
        """What it hears as it wakes: first its checklist, which it looks at before anything else."""
        line = or_none(self._todo.heard) if self._todo is not None else None
        return super().notes_for(f"{said}\n{line['text']}" if line is not None else said)

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        own = {TODO} if self._todo is not None else frozenset[str]()
        return super().names | _LOOKS | own | ({DEEDS} if self._deeds is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        own = [each.schema() for each in (self._todo, self._deeds) if each is not None]
        return [*super().schemas(), *looking(), *own]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name == TODO and self._todo is not None:
            return self._todo.do(arguments)
        if name == DEEDS and self._deeds is not None:
            return self._deeds.do(arguments)
        if name not in _LOOKS:
            return super()._do(name, arguments)
        crew = Crew(self._journal, self._session, hears_all=False)
        if name == "heinzel_list":
            return crew.everybody(about := About.model_validate(arguments).about, elsewhere(self._kernel, about))
        whom = Whom.model_validate(arguments).name
        one = crew.others.named(whom, "") if whom.strip() else crew.others.one(self._session)
        if one is None:
            msg = "Your own records can't be read; your page in the app says what is damaged"
            raise HeinzelError(msg)
        return json.dumps(crew.whole(one).said, ensure_ascii=False)


__all__ = ["OwnRunTools"]
