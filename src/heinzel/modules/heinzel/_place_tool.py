"""The one tool with which a Heinzel keeps the places its person named: “I'm at home now” (ADR 0264).

What the person writes themselves counts at once, with an Undo. Words of a page, a mail, a file, a helper or another
program never set, move or forget a place: once such words are in the talk, or some from another computer of theirs, the
person's own message, typed here, has to name it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._place_rules",
    "heinzel.modules.heinzel._place_undo",
    "heinzel.modules.heinzel._rule_places",
    "heinzel.modules.heinzel._rule_runs",
]

import contextlib
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal, get_args

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._place_rules import needed
from heinzel.modules.heinzel._place_undo import remember, town_of, write_change
from heinzel.modules.heinzel._rule_places import touch
from heinzel.modules.heinzel._rule_runs import with_rules
from heinzel.services.core import _jobs_changed
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel
from heinzel.spec._named_places import MOST_NAME, NamedPlace, NamedPlaces, plain_name, same_words
from heinzel.spec._place import who_asks

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

NAME: Final = "named_place"
SWITCH: Final = "home_and_work"
_APPS: Final = frozenset({"iphone-app", "ipad-app", "mac-app"})
_DESCRIPTION: Final = (
    "Keep the places your person names: home, work, or any other, like “parents” or “Garden”. Use it when they say "
    "“I'm at home now”, “this is my parents' house” or “call this place Garden” (do=here: hz takes where they are "
    "now), “my parents live in Porto” (do=town), “call it Garden” or “near is 3 km” (do=change), “forget Garden” "
    "(do=forget), “which places do you know?” (do=list). Take their own word as the name; if it is not clear which "
    "name they want, ask once. It counts at once, with an Undo. Tasks on a trigger can then ask whether they are near "
    "it or how far from it. “This is the garden” is do=here; never use it to fill a gap. An "
    "address is no town: hz looks nothing up; they say it once more when they are there."
)
_NOT_THEIRS: Final = (
    "Nothing was done: somebody else's words are in this chat, so your person's own message has to name the place"
    "{more}. Say in one sentence “Please write that yourself”, with the words they could use"
)
_FORGET: Final = re.compile(
    r"(?:(?:yes|ja),? )?(?:(?:please|bitte) )?(?:forget|delete|remove|vergiss|lösche|entferne) (.{1,80})",
    re.IGNORECASE,
)
_UNDO: Final = "An Undo stands below your answer."

What = Literal["here", "town", "change", "forget", "list"]


class PlaceWish(BaseModel):
    """What the tool takes."""

    model_config = ConfigDict(extra="forbid")

    do: What
    place: str = Field(default="", max_length=80)
    name: str | None = Field(default=None, max_length=80)
    town: str = Field(default="", max_length=120)
    km: float | None = None
    sure: bool = False
    why: str = Field(default="", exclude=True)
    """Some models say why, as with the tools beside this one; nothing reads it."""


class PlaceTool:
    """What one turn in a chat does with the places of its person."""

    def __init__(  # noqa: PLR0913 - whose turn it is, and whose words are in it
        self,
        crud: "SessionCrud",
        session: str,
        kernel: "Kernel | None",
        *,
        turn: str | None = None,
        run: bool = False,
        theirs: Callable[[], bool] = lambda: False,
        heard: Callable[[], bool] = lambda: True,
        words: str = "",
    ) -> None:
        """`theirs`: whether the person's own message still leads this turn; `heard`: whether others' words are in it.

        `words`: what the person has just written themselves. `run`: nobody watches, so there is no such tool.
        """
        self._crud, self._session, self._kernel, self._turn = crud, session, kernel, turn
        self._run, self._theirs, self._heard, self._words = run, theirs, heard, words
        remember(kernel)

    @property
    def names(self) -> frozenset[str]:
        """The tool, where this hz has places and they are switched on."""
        has = self._kernel is not None and self._kernel.provides(NamedPlaces)
        return frozenset({NAME}) if has and not self._run and users_feature_enabled(SWITCH) else frozenset()

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees it."""
        if not self.names:
            return []
        fields: dict[str, JsonValue] = {
            "do": {"type": "string", "enum": list(get_args(What))},
            "place": {
                "type": "string",
                "maxLength": MOST_NAME,
                "description": "The name of the place, in your person's own word: “home”, “work”, “Garden”.",
            },
            "name": {"type": "string", "maxLength": MOST_NAME, "description": "With change: what it is called now."},
            "town": {"type": "string", "description": "With town: a town, with its country if they said it."},
            "km": {
                "type": "number",
                "description": "How near counts as being there, 0.2 to 100. Leave it out unless they said it: it is 1.",
            },
            "sure": {
                "type": "boolean",
                "description": "With forget: true once they know which tasks need the place and want it gone anyway.",
            },
        }
        schema: dict[str, JsonValue] = {
            "type": "object",
            "properties": fields,
            "additionalProperties": False,
            "required": ["do"],
        }
        return [{"name": NAME, "description": _DESCRIPTION, "schema": schema}]

    def knows(self, name: str) -> bool:
        """Whether it is this tool."""
        return name in self.names

    def dispatch(self, _name: str, arguments: "Mapping[str, JsonValue]") -> str:
        """Do what the model says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        wish, places = PlaceWish.model_validate(dict(arguments)), self._places()
        if wish.do == "list":
            return self._listed(places)
        if not wish.place.strip():
            msg = "Name the place: place, in your person's own word"
            raise HeinzelError(msg)
        self._refuse_strangers(wish, places.one(wish.place))
        match wish.do:
            case "here":
                return self._set(places, wish, lambda: places.set_here(wish.place, wish.km))
            case "town":
                if not wish.town.strip():
                    msg = "Name the town: town, like “Porto, Portugal”"
                    raise HeinzelError(msg)
                return self._set(places, wish, lambda: places.set_town(wish.place, wish.town, wish.km))
            case "change":
                return self._change(places, wish)
            case "forget":
                return self._forget(places, wish)

    def _places(self) -> NamedPlaces:
        if self._kernel is None or not self._kernel.provides(NamedPlaces):
            msg = "This hz keeps no places"
            raise HeinzelError(msg)
        return self._kernel.resolve(NamedPlaces)

    def _refuse_strangers(self, wish: PlaceWish, place: NamedPlace | None) -> None:
        """Let only the person's own words do it.

        Raises:
            HeinzelError: If a stranger's words may have wanted it.
        """
        if self._theirs() and not self._heard():
            return
        names = {wish.place, *([place.name] if place is not None else [])}
        missing = "" if any(_says(self._words, name) for name in names) else " "
        for what, said in (("the town", wish.town if wish.do == "town" else ""), ("the new name", wish.name or "")):
            if said and not _says(self._words, said.split(",")[0]):
                missing = f" and {what}"
        if wish.km is not None and f"{wish.km:g}" not in self._words.replace(",", "."):
            missing = " and how many kilometres"
        if not self._theirs() or missing:
            raise HeinzelError(_NOT_THEIRS.format(more=missing.rstrip()))

    def _set(self, places: NamedPlaces, wish: PlaceWish, do: Callable[[], NamedPlace]) -> str:
        before = places.one(wish.place)
        now = self._write(before, do)
        assert now is not None  # noqa: S101 - `do` sets one
        said = [f"Done: {_name(now)} is {town_of(now)}, and up to {now.km:g} km counts as being there."]
        if before is not None:
            said.append(f"It was {town_of(before)} until now.")
        if now.rough:
            said.append("Name the whole town, so that they see it is the right one. When they are there, they say so.")
        elif (asker := who_asks()) is None or asker.screen not in _APPS:
            said.append("Said once more in the Heinzel app on their iPhone when they are there, it is exact.")
        if touching := [each for each in places.all() if each.id != now.id and touch(each, now)]:
            named = " and ".join(_name(each) for each in touching)
            said.append(f"Its circle touches that of {named}, so they can be at both; say so.")
        if missing := _missing(places):
            said.append(f"So that hz hears when they come and go: {missing}. Say that in a sentence.")
        return " ".join([*said, _UNDO])

    def _change(self, places: NamedPlaces, wish: PlaceWish) -> str:
        before = self._meant(places, wish)
        if wish.name is None and wish.km is None:
            msg = "Say what changes: name or km"
            raise HeinzelError(msg)
        now = self._write(before, lambda: places.change(before.id, name=wish.name, km=wish.km))
        assert now is not None  # noqa: S101 - as above
        renamed = f" It was called {_name(before)}; its tasks go on with the new name." if wish.name else ""
        return f"Done: {_name(now)}, up to {now.km:g} km counts as being there.{renamed} {_UNDO}"

    def _forget(self, places: NamedPlaces, wish: PlaceWish) -> str:
        before = self._meant(places, wish)
        if self._heard():
            # A question about home names it too. Ask again unless the entire request is about forgetting this place.
            request = _FORGET.fullmatch(" ".join(self._words.split()).rstrip(".!"))
            if not request or places.one(request[1]) != before:
                raise HeinzelError(_NOT_THEIRS.format(more=" and ask to forget it"))
        tasks = ", ".join(f"“{each}”" for each in self._tasks(places, before))
        if tasks and not wish.sure:
            return (
                f"Nothing was forgotten yet: these tasks need {_name(before)}: {tasks}. Without it that part of them "
                "is not known. Tell your person that and ask; only if they still want it, call this again with sure"
            )
        self._write(before, lambda: places.forget(before.id))
        without = (
            f" For these tasks that part is not known now, so they may miss a coming or a leaving: {tasks}. Say that, "
            "and offer to set their rule anew without this place."
            if tasks
            else ""
        )
        return f"Done: {_name(before)} is forgotten.{without} The Undo below your answer works for one day."

    def _write(self, before: NamedPlace | None, do: Callable[[], NamedPlace | None]) -> NamedPlace | None:
        journal, author = JobJournal(self._crud), Author("heinzel", "", self._turn)
        now = write_change(
            self._crud, self._session, before, do, lambda writer: journal.marks(writer, author), self._turn
        )
        if self._kernel is not None:
            _jobs_changed.tell(self._kernel.settings.state_dir)
        return now

    def _meant(self, places: NamedPlaces, wish: PlaceWish) -> NamedPlace:
        if (found := places.one(wish.place)) is not None:
            return found
        names = ", ".join(_name(each) for each in places.all()) or "none"
        msg = f"There is no place “{wish.place[:MOST_NAME]}”. There are: {names}"
        raise HeinzelError(msg)

    def _tasks(self, places: NamedPlaces, place: NamedPlace) -> list[str]:
        """The tasks that need it, by the records of now and by what the background service saw last."""
        found = list(places.tasks(place.id))
        if self._kernel is not None:
            with contextlib.suppress(HeinzelError, OSError):
                now = datetime.now(UTC)
                its = needed(self._kernel, self._crud, with_rules(self._crud, now), now)
                found += its.tasks.get(place.id, [])
        return list(dict.fromkeys(found))

    def _listed(self, places: NamedPlaces) -> str:
        if not (named := places.all()):
            return "Your person has named no place yet. They do it by telling you where they are: “I'm at home now”."
        lines = [_standing(places, each) for each in named]
        if missing := _missing(places):
            lines.append(f"What is missing: {missing}.")
        return "\n".join(lines)


def _missing(places: NamedPlaces) -> str:
    """What the person has to press, where the service can say it."""
    return str(getattr(places, "missing", str)()).rstrip(".")


def _standing(places: NamedPlaces, place: NamedPlace) -> str:
    stands = places.standing(place.id)
    if stands.inside is None:
        now = f"not known whether they are there: {stands.why}"
    elif stands.inside:
        now = "they are there now"
    else:
        now = f"they are about {max(1, round(stands.km))} km away" if stands.km is not None else "they are not there"
    tasks = places.tasks(place.id)
    needs = f"; needed by {', '.join(f'“{each}”' for each in tasks)}" if tasks else ""
    return f"- {place.name}: {town_of(place)}, up to {place.km:g} km; {now}{needs}"


def _name(place: NamedPlace) -> str:
    return f"“{place.name}”"


def _says(text: str, name: str) -> bool:
    """Whether the text has this name in it, or another word for the same place, as whole words."""
    text = " ".join(text.split()).casefold()
    return any(re.search(rf"(?<!\w){re.escape(each)}(?!\w)", text) for each in {plain_name(name), *same_words(name)})


__all__ = ["NAME", "PlaceTool", "PlaceWish"]
