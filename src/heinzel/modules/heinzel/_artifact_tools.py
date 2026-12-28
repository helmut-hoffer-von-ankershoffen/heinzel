"""The one tool with which a Heinzel makes a widget, changes it and takes it away again (ADR 0238).

A widget only shows something to its person: it gives the Heinzel no right and sends nothing anywhere. So what the
person asks for in a chat stands at once, with an Undo.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._artifact_rules",
    "heinzel.modules.heinzel._artifact_sentence",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._own_tools",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import json
import secrets
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, Literal, cast, get_args

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal, Kept
from heinzel.modules.heinzel._artifact_memory import recall
from heinzel.modules.heinzel._artifact_models import (
    MAX_SCRIPT,
    MAX_TITLE,
    WHERE,
    Artifact,
    Countdown,
    Dates,
    File,
    Given,
    GivenLine,
    GivenList,
    GivenValue,
    Notes,
    Page,
    Place,
    Point,
    RandomNumber,
    Report,
    Shows,
)
from heinzel.modules.heinzel._artifact_pages import (
    DataWish,
    Made,
    PageWish,
    RuleWish,
    Word,
    goes_on,
    heard_of,
    schema_of_data,
    schema_of_rules,
    settled,
)
from heinzel.modules.heinzel._artifact_reading import Reading, plain_name
from heinzel.modules.heinzel._artifact_refresh import MAX_REPEATED, keep_page
from heinzel.modules.heinzel._artifact_rules import by_their_time
from heinzel.modules.heinzel._artifact_sentence import ask_back, heard_of_rules
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._own_tools import moment
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import day_and_clock
from heinzel.spec._contributions import Size
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.kernel import Kernel
    from heinzel.spec._private_data import DataRights

NAME: Final = "widget"
_DESCRIPTION: Final = (
    "Make a widget for your person: a small card that stays on Today, the first page of hz, or in the top bar of its "
    "window. People also call Today the About page, home or the start page: each of these is Today, so say that it is "
    "on Today and nothing of another page. Use it whenever they ask for a widget, or for something to stand on Today "
    "or in the top bar or menu, "
    "like “create a widget that shows a random number”. It is there at once. Every wish about one that is there is "
    "do=change with only what changes: “bigger” is size, “put it in the top menu” is place, “from 1 to 6” is from and "
    "to, “every ten seconds” is every; “take it off” is do=remove. Don't ask back: choose what they did not say. "
    "Notes, dates, job reports and files are read by hz itself: you need no right for them and hear nothing of them."
)
_KIT: Final = """
Build it from hz's own parts, which follow the theme; plain HTML for the rest. Close each part. data=NAME gives one its
rows, or write them inside, a line each: Name: 3, or A | B | C below a first line of names. Never invent a value.
<hz-number label column unit was good=up|down of=last|sum|average|min|max|count></hz-number>
<hz-chart kind=line|bar|area|share title x y="merged: Merged, opened: Opened" unit goal></hz-chart>
<hz-table title columns="start: Day, n: Count" sort="start desc" filter="Kind" sum="n"></hz-table>
<hz-tabs><section title="…">…</section></hz-tabs> <hz-note kind=info|good|warn|bad title>…</hz-note>
<hz-progress label value max unit></hz-progress>
<hz-choice name label options="Day, Week"></hz-choice> (on(name) hears it)
class="row" puts things beside each other, class="card" is a box. No colours, fonts or sizes: hz sets them.
More, with an example: skill make-a-page.
"""
"""What a small model has to know of the parts of a page (ADR 0244): ten lines, and the rest in a skill."""
_PAGE: Final = (
    "page: anything else: a chart, a table, several things together, a board or a game, as HTML in html. Use it when "
    "they want to see a chart, a table or HTML in the chat, and for every number a tool of yours can read: hz makes "
    "the calls of data itself and draws what comes, so don't copy rows."
    f"{_KIT}"
    "script is only for what the parts can't do: JavaScript without document, window or net; show(html) draws, "
    "on(NAME, value => …) hears an element with data-do=NAME, data.NAME.rows are the rows, "
    "on('data', data => …) new ones."
)
_KEEPING: Final = (
    "A value, list or line of yours stays as it is until you say it anew. To keep one up to date, make a job for it "
    "with your own schedule; each run then calls this tool with do=change and the new value."
)
_IN_A_RUN: Final = (
    "Say the new value of a widget you made earlier: value for a value, lines for a list, and for a line one more "
    "point in lines, like “Mon 21: 3”, which goes on at its end. Name the widget. do=list shows which there are."
)
_CALLED: Final = {
    "random": "Random number",
    "countdown": "Countdown",
    "notes": "Notes",
    "dates": "Next dates",
    "report": "Latest report",
    "file": "File",
    "value": "Value",
    "list": "List",
    "line": "Line",
    "page": "Page",
}
"""Above a widget that got no title: a small model forgets it now and then."""
_CHAT: Final[Place] = "chat"
_COPIED: Final = 4
"""So many typed rows are rather those of a tool."""
_BEGINS: Final[dict[str, Size]] = {
    "notes": "small",
    "report": "medium",
    "file": "medium",
    "line": "medium",
    "page": "medium",
}
"""How large one begins; the others are small."""
_IN_WORDS: Final[dict[tuple[str, ...], str]] = {
    ("today",): "on Today",
    ("top",): "in the top bar",
    ("today", "top"): "on Today and in the top bar",
    ("chat",): "below your answer in the chat",
    ("today", "chat"): "on Today, and still in the chat",
    ("top", "chat"): "in the top bar, and still in the chat",
    ("today", "top", "chat"): "on Today and in the top bar, and still in the chat",
    (): "nowhere now",
}


What = Literal[
    "random-number",
    "countdown",
    "note-count",
    "latest-notes",
    "notes-per-day",
    "next-dates",
    "job-report",
    "file",
    "value",
    "list",
    "line",
    "page",
]
_NOTES: Final[dict[str, What]] = {"count": "note-count", "latest": "latest-notes", "per-day": "notes-per-day"}
_AS_SAID: Final[dict[str, What]] = {
    "random": "random-number",
    "countdown": "countdown",
    "notes": "note-count",
    "dates": "next-dates",
    "report": "job-report",
    "file": "file",
    "value": "value",
    "list": "list",
    "line": "line",
    "page": "page",
}
_SHAPES: Final[dict[str, tuple[type[Any], dict[str, Any], tuple[str, ...]]]] = {
    "random-number": (RandomNumber, {}, ()),
    "countdown": (Countdown, {}, ("until",)),
    "note-count": (Notes, {"view": "count"}, ()),
    "latest-notes": (Notes, {"view": "latest"}, ()),
    "notes-per-day": (Notes, {"view": "per-day"}, ()),
    "next-dates": (Dates, {}, ()),
    "job-report": (Report, {}, ("job_id",)),
    "file": (File, {}, ("path",)),
    "value": (GivenValue, {}, ("value",)),
    "list": (GivenList, {}, ("lines",)),
    "line": (GivenLine, {}, ("points",)),
}
"""Each word of the tool: what it is kept as, what it always says of it, and what it can't do without."""
_NEEDED: Final = {
    "until": "until, like 2027-01-01T00:00",
    "job_id": "job, the title of one of your jobs",
    "path": "file, its path in Files",
    "value": "value",
    "lines": "lines, one to eight",
    "points": "lines, each a day and a number, like “Mon 21: 3”",
}


def _point(said: str) -> Point:
    """“Mon 21: 3” as a point.

    Raises:
        HeinzelError: If no number stands behind the colon.
    """
    at, _, number = said.rpartition(":")
    try:
        return Point(at=" ".join(at.split()) or "now", value=float(number.strip().replace(",", ".")))
    except ValueError:
        msg = "Each of the lines of a line is a day and a number, like “Mon 21: 3”"
        raise HeinzelError(msg) from None


class Wish(BaseModel):
    """What the tool takes."""

    model_config = ConfigDict(extra="forbid")

    do: Literal["make", "change", "remove", "list", "read"]
    widget: str = ""
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    shows: What | None = None
    low: int | None = Field(default=None, alias="from")
    high: int | None = Field(default=None, alias="to")
    until: str | None = Field(default=None, max_length=40)
    many: int | None = None
    tag: str | None = None
    job: str | None = None
    file: str | None = None
    value: str | float | None = None
    unit: str | None = None
    lines: list[str] | None = None
    html: str | None = Field(default=None, max_length=MAX_SCRIPT)
    script: str | None = Field(default=None, max_length=MAX_SCRIPT)
    data: list[DataWish] | None = None
    rules: list[RuleWish] | None = None
    every: int | None = None
    place: Literal["chat", "today", "top", "both"] | None = None
    size: Size | Literal["bigger", "smaller"] | None = None
    move: Literal["first", "last"] | None = None
    why: str = Field(default="", max_length=MAX_WHY)

    def shown(self, before: Shows | None, job: Callable[[str], str]) -> Shows | None:
        """What it shows by these words, on top of what it showed `before`; None when they say nothing of it.

        `job`: the id of the job that is meant by a word.

        Raises:
            HeinzelError: If something of it is missing, or a moment has passed.
        """
        kind = self.shows or (_AS_SAID[before.kind] if before is not None else None)
        if isinstance(before, Notes) and self.shows is None:
            kind = _NOTES[before.view]
        if kind is None:
            return None
        named = self._named(kind, job)
        if not named and self.shows is None:
            return None
        shape, always, needs = _SHAPES[kind]
        old = before.model_dump() if before is not None and isinstance(before, shape) else {}
        if missing := [name for name in needs if name not in named and name not in old]:
            msg = f"{kind} needs {_NEEDED[missing[0]]}"
            raise HeinzelError(msg)
        return cast("Shows", shape.model_validate(old | always | named))

    def of_a_page(self) -> PageWish:
        """What it says of a page."""
        return PageWish(self.html, self.script, self.data, self.rules, self.every)

    def _named(self, kind: str, job: Callable[[str], str]) -> dict[str, Any]:
        """The parts of it these words name."""
        said: dict[str, Any] = {}
        match kind:
            case "random-number":
                said = {"low": self.low, "high": self.high}
            case "countdown":
                said = {"until": moment(self.until, datetime.now(UTC)) if self.until else None}
            case "note-count" | "latest-notes" | "notes-per-day":
                said = {"tag": self.tag, "many": self.many}
            case "next-dates":
                said = {"many": self.many}
            case "job-report":
                said = {"job_id": job(self.job) if self.job else None}
            case "file":
                said = {"path": self.file}
            case "value":
                said = {"value": None if self.value is None else f"{self.value}", "unit": self.unit}
            case "list":
                said = {"lines": self.lines or None}
            case _:
                said = {"points": [_point(each) for each in self.lines] if self.lines else None, "unit": self.unit}
        return {name: value for name, value in said.items() if value is not None}


def _schema() -> "dict[str, JsonValue]":
    def text(said: str, **more: "JsonValue") -> "JsonValue":
        return {"type": "string", **more, "description": said}

    fields: dict[str, JsonValue] = {
        "do": {"type": "string", "enum": ["make", "change", "remove", "list", "read"]},
        "widget": text("With change, remove and read: which one, by its id; leave it out for the newest one."),
        "title": text(
            "What stands above it, a few words in the language of the message that asks for it.", maxLength=MAX_TITLE
        ),
        "shows": text(
            "With make. random-number: another one at each press, also for dice. countdown: the time left until a "
            "moment. note-count, latest-notes, notes-per-day (a line over the last days): the notes you all keep. "
            "next-dates: their calendar. job-report: the latest of one of your jobs. file: a text file in Files. "
            f"value, list, line: what you say. {_PAGE}",
            enum=list(get_args(What)),
        ),
        "from": {"type": "integer", "description": "random-number: the smallest; 1 if left out."},
        "to": {"type": "integer", "description": "random-number: the largest; 100 if left out."},
        "until": text("countdown: the moment, like 2027-01-01T00:00."),
        "many": {"type": "integer", "description": "How many dates (3), notes or days (7)."},
        "tag": text("Of the notes only those with this tag."),
        "job": text("job-report: the title of your job."),
        "file": text("file: its path in Files, like list.txt."),
        "value": text("value: the number or words."),
        "unit": text("value and line: the unit, like °C."),
        "lines": {
            "type": "array",
            "items": {"type": "string"},
            "description": "list: up to eight lines. line: each a day and a number, like “Mon 21: 3”, oldest first.",
        },
        "html": text("page: the whole HTML; read shows the one it has.", maxLength=MAX_SCRIPT),
        "script": text("page: the whole script, if it needs one.", maxLength=MAX_SCRIPT),
        "data": schema_of_data(),
        "rules": schema_of_rules(),
        "every": {
            "type": "integer",
            "description": "A new number, or a new look, every so many seconds; 3600 is hourly. For a page hz does it "
            "itself, without a job of yours.",
        },
        "place": text(
            "chat: below this answer, only for a page, for what they want to see now or here. today: the page Today, "
            "also called start, home, About page or screen. top: the top bar or menu. both: today and top. One that is "
            "in the chat goes to Today with do=change and place=today; never make it twice.",
            enum=["chat", "today", "top", "both"],
        ),
        "size": text("How much room it takes on Today.", enum=[*get_args(Size), "bigger", "smaller"]),
        "move": text("With change: to the front or the end of Today.", enum=["first", "last"]),
        "why": text("With change and remove: why, in a few words your person reads."),
    }
    schema: JsonValue = {"type": "object", "properties": fields, "additionalProperties": False, "required": ["do"]}
    return {"name": NAME, "description": _DESCRIPTION, "schema": schema}


def _schema_in_a_run() -> "dict[str, JsonValue]":
    fields: dict[str, JsonValue] = {
        "do": {"type": "string", "enum": ["change", "list"]},
        "widget": {"type": "string", "description": "With change: which one, by its title or id."},
        "value": {"type": "string", "description": "Of a value: the new number or words."},
        "lines": {"type": "array", "items": {"type": "string"}, "description": "Of a list or a line."},
    }
    schema: JsonValue = {"type": "object", "properties": fields, "additionalProperties": False, "required": ["do"]}
    return {"name": NAME, "description": _IN_A_RUN, "schema": schema}


class ArtifactTools:
    """What one turn does with what its Heinzel made."""

    def __init__(  # noqa: PLR0913 - whose they are, and what this turn knows
        self,
        crud: SessionCrud,
        session: str,
        *,
        kernel: "Kernel | None" = None,
        run: bool = False,
        turn: str | None = None,
        heard: Callable[[], bool] = lambda: False,
        rights: "DataRights | None" = None,
        word: "Callable[[], Word]" = lambda: Word(),  # noqa: PLW0108 - a lazy name is looked up when it is called
        hears_all: bool = True,
        repeats: Callable[[], None] = lambda: None,
    ) -> None:
        """`run`: nobody watches this turn; `heard`: whether a stranger's words are in it by now; `word`: the person's.

        `hears_all`: also words written after a read, which another chat goes without (ADR 0193). `repeats`: told before
        the turn hears such words again, for they are no cleaner than when they were written.
        """
        self._journal, self._session, self._run = ArtifactJournal(crud), session, run
        self._asked_back, self._asked = False, set[str]()
        self._rights, self._used = rights, dict[tuple[str, float], tuple[str, str]]()
        self._jobs, self._crud, self._kernel, self._word = JobJournal(crud), crud, kernel, word
        self._turn, self._heard, self._hears_all, self._repeats = turn, heard, hears_all, repeats

    @cached_property
    def _offered(self) -> bool:
        """In a chat always; in a run nobody watches only when there is a widget whose value it can say."""
        return not self._run or bool(self._given())

    def _given(self) -> list[Kept]:
        with contextlib.suppress(HeinzelError, OSError):
            return [each for each in self._journal.kept(self._session) if isinstance(each.artifact.shows, Given)]
        return []

    @property
    def names(self) -> frozenset[str]:
        """The tool, where it is offered."""
        return frozenset({NAME}) if self._offered else frozenset()

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees it."""
        return [] if not self._offered else [_schema_in_a_run() if self._run else _schema()]

    def knows(self, name: str) -> bool:
        """Whether it is this tool."""
        return name in self.names

    def dispatch(self, _name: str, arguments: "Mapping[str, JsonValue]") -> str:
        """Do what the model says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        wish = Wish.model_validate(dict(arguments))
        if self._run and wish.do != "list":
            return self._say(wish)
        match wish.do:
            case "list":
                return self._listed()
            case "make":
                return self._make(wish)
            case "read":
                return self._script(self._meant(wish))
            case "remove":
                return self._remove(wish)
            case _:
                return self._change(wish)

    def _remove(self, wish: Wish) -> str:
        kept = self._meant(wish)
        gone, author = kept.artifact, self._author(wish)
        self._journal.remove(self._session, gone.artifact_id, author)
        self._keeps(gone, None)
        named = "It" if self._left_out(kept) else f"“{gone.title}”"
        ends = goes_on(gone.shows) if isinstance(gone.shows, Page) else ""
        also = f" With it ended: {ends} Say that too: nothing of it is looked at or told any more." if ends else ""
        return f"{named} is gone, with an Undo below your answer that brings all of it back.{also} One short sentence."

    def _say(self, wish: Wish) -> str:
        """What a run may do: a new value for a widget of its own Heinzel, and nothing else.

        Raises:
            HeinzelError: If it wants more, or names none.
        """
        more = wish.model_fields_set - {"do", "widget", "value", "lines", "why"}
        if wish.do != "change" or more:
            msg = "In a run you only say new values: do=change with widget, and value or lines"
            raise HeinzelError(msg)
        there = self._given()
        if not wish.widget and len(there) > 1:
            msg = f"Name the widget. {self._listed()}"
            raise HeinzelError(msg)
        meant = (self._meant(wish) if wish.widget else there[0]).artifact
        given = wish.shown(meant.shows, self._job)
        if not isinstance(given, Given):
            msg = "Nothing was said: a value needs value, a list or a line needs lines"
            raise HeinzelError(msg)
        self._journal.say(self._session, meant.artifact_id, given, self._author(wish))
        return f"“{meant.title}” shows it now."

    def _job(self, said: str) -> str:
        jobs = [each.job for each in self._jobs.standing(self._session).jobs]
        wanted = said.strip().casefold()
        found = [each for each in jobs if wanted in {each.job_id.casefold(), each.title.casefold()}]
        if not found:
            msg = f"You have no such job. Yours: {', '.join(f'“{each.title}”' for each in jobs) or 'none'}"
            raise HeinzelError(msg)
        return found[0].job_id

    def _script(self, kept: Kept) -> str:
        if not isinstance(shows := kept.artifact.shows, Page):
            return line_of(kept.artifact)
        if self._left_out(kept):
            return "What it holds is left out here: it may repeat your person's own data. Write it anew instead."
        parts = [line_of(kept.artifact), shows.drawn, f"<script>\n{shows.script}\n</script>" if shows.script else ""]
        return "\n".join([*filter(None, parts), f"data: {_data_of(shows)}"])

    def _make(self, wish: Wish) -> str:
        made = None
        if wish.shows == "page" or wish.html is not None:
            self._ask_back(wish)
            made = self._page(wish, None)
        shows = made.page if made is not None else wish.shown(None, self._job)
        if shows is None:
            msg = f"A new widget needs shows: {', '.join(get_args(What))}"
            raise HeinzelError(msg)
        artifact = Artifact(
            artifact_id=f"art-{secrets.token_hex(4)}",
            title=" ".join((wish.title or "").split()) or _CALLED[shows.kind],
            shows=shows,
            places=self._places(wish, shows, []),
            size=_sized(wish.size, _BEGINS.get(shows.kind, "small")) or _BEGINS.get(shows.kind, "small"),
            every=None if made is not None else wish.every,
            made_at=datetime.now(UTC),
        )
        kept = self._journal.make(self._session, artifact, self._author(wish))
        if made is not None:
            return self._stands(kept, made=self._keeps(kept, made), wanted=wish.place)
        said = self._stands(kept)
        return f"{said} {_KEEPING}" if isinstance(shows, Given) else said

    def _ask_back(self, wish: Wish) -> None:
        """Say once in a turn what a small model often misses; the same wish again is what it wants.

        Raises:
            HeinzelError: If there is a page of it already, or its rows look like those of a tool.
        """
        if self._asked_back:
            return
        kept = [each for each in self._journal.kept(self._session) if isinstance(each.artifact.shows, Page)]
        tools = {plain_name(value.tool) for value in wish.data or [] if value.tool}
        moves = wish.place not in {None, _CHAT}
        there = next(
            (
                each
                for each in reversed(kept)
                if (moves and each.artifact.places == [_CHAT]) or tools & _read_by(each.artifact)
            ),
            None,
        )
        said = ""
        if there is not None:
            one = there.artifact.artifact_id
            named = one if self._left_out(there) else f"{one}, “{there.artifact.title}”,"
            said = (
                f"{named} stands {'in the chat' if _CHAT in there.artifact.places else 'there'} "
                f"already. To change that one or put it elsewhere, say do=change, widget={one} "
                "and what is new: place, every, data. Only if your person wants another one besides, say make again"
            )
        elif any(len(each.rows or []) >= _COPIED for each in wish.data or []):
            said = (
                "If a tool of yours gave you these rows, name it in data with tool and args and leave rows out: hz "
                "reads it itself. Only if no tool did, say it again as it is"
            )
        if said:
            self._asked_back = True
            raise HeinzelError(said)

    def _page(self, wish: Wish, meant: Artifact | None) -> Made | None:
        """The page this wish makes of the one that is meant; None when it says nothing of it.

        Raises:
            HeinzelError: If something of it doesn't fit, or a value can't be read; the text is for the model.
        """
        told = wish.of_a_page()
        if not told:
            return None
        if self._kernel is None:
            msg = "Pages can't be made here"
            raise HeinzelError(msg)
        before = meant.shows if meant is not None and isinstance(meant.shows, Page) else None
        others = [each.artifact.shows for each in self._journal.kept(self._session)]
        used = sum(
            value.read is not None and value.read.every is not None
            for page in others
            if isinstance(page, Page) and page != before
            for value in page.data
        )
        made = told.page(
            before,
            Reading(self._kernel, self._crud, self._session, self._rights),
            replace(self._word(), used=self._used),
            job=self._job,
            room=MAX_REPEATED - used,
        )
        if any(got.foreign for got in made.looks.values()):
            self._repeats()  # the model hears the names of its fields, also in what goes wrong from here on
        # What was read before still says which columns there are.
        held = recall(self._kernel.settings.state_dir, meant.artifact_id).values if meant is not None else {}
        was = {name: each.rows for name, each in held.items()}
        rows = was | {name: got.rows for name, got in made.looks.items()}
        said = self._word().message
        made.page = by_their_time(settled(made.page, rows), before, made.told, rows, was, said)
        if (why := ask_back(made.page, before, made.told, said)) and why not in self._asked:
            self._asked.add(why)
            raise HeinzelError(why)
        return made

    def _keeps(self, artifact: Artifact, made: Made | None) -> Made | None:
        """Keep what was read, let the background service know, and bring the rights to alert in line."""
        if self._kernel is not None and isinstance(artifact.shows, Page):
            looks, told = (made.looks, made.told) if made is not None else (None, ())
            author = Author("heinzel", turn=self._turn)
            self._used |= {(rule.do, rule.limit): (rule.value, rule.way) for rule in told}
            keep_page(self._kernel, self._crud, self._session, artifact, looks, told, author)
        return made

    def _places(self, wish: Wish, shows: Shows, now: list[Place]) -> list[Place]:
        """Where it stands then. A page stays in its chat, and goes elsewhere only by the person's word."""
        page = isinstance(shows, Page)
        place = wish.place or (_CHAT if page else "today")
        wanted: list[Place] = [_CHAT] if place == _CHAT else [*WHERE[place]]
        if not page:
            return ["today"] if place == _CHAT else wanted
        word, stays = self._word(), [each for each in now if each == _CHAT]
        may = [each for each in wanted if each == _CHAT or each in now or word.may_stand(each)]
        if len(may) < len(wanted):  # it stands here with the button that puts it there
            return [*(each for each in get_args(Place) if each in {*now, *may, _CHAT})]
        return [each for each in get_args(Place) if each in {*may, *stays}]

    def _change(self, wish: Wish) -> str:
        kept = self._meant(wish)
        meant = kept.artifact
        page = meant.shows if isinstance(meant.shows, Page) else None
        made = self._page(wish, meant) if page is not None or wish.shows == "page" else None

        def change(now: Artifact) -> Artifact:
            if made is not None and now.shows != meant.shows:
                msg = "It was changed meanwhile; look at it with read and say it again"
                raise HeinzelError(msg)
            shows = made.page if made is not None else None if page is not None else wish.shown(now.shows, self._job)
            named: dict[str, Any] = {
                "title": " ".join(wish.title.split()) if wish.title and wish.title.strip() else None,
                "shows": shows,
                "places": self._places(wish, shows or now.shows, now.places) if wish.place else None,
                "size": _sized(wish.size, now.size),
                "every": None if page is not None or made is not None else wish.every,
                "order": self._end(wish.move) if wish.move else None,
            }
            update = {name: value for name, value in named.items() if value is not None}
            return Artifact.model_validate(now.model_dump() | update)

        after = self._journal.change(self._session, meant.artifact_id, change, self._author(wish))
        self._keeps(after, made)
        untold = self._left_out(kept) and after.title == meant.title
        return self._stands(after, untold=untold, made=made, wanted=wish.place)

    def _end(self, move: str) -> float:
        """A place before, or after, all others of Today; the cards of hz itself have 0 to 1000."""
        orders = [each.artifact.order for each in self._journal.kept(self._session)]
        return min(-1.0, *orders) - 1 if move == "first" else max(1000.0, *orders) + 1

    def _author(self, wish: Wish) -> Author:
        heard = self._heard()
        return Author("heinzel", "" if heard else wish.why, self._turn, after_reading=heard)

    def _meant(self, wish: Wish) -> Kept:
        """The one that is meant: by its id, or by its title, else the one that was made or changed last.

        Raises:
            HeinzelError: If there is none.
        """
        kept = self._journal.kept(self._session)
        if not wish.widget and kept:
            return self._hear(max(kept, key=lambda each: each.event.seq))
        said = wish.widget.strip().casefold()
        found = [each for each in kept if said in {each.artifact.artifact_id, each.artifact.title.casefold()}]
        if not found:
            msg = f"There is no such widget. {self._listed()}"
            raise HeinzelError(msg)
        return self._hear(found[-1])

    def _hear(self, kept: Kept) -> Kept:
        """One whose words the turn is about to hear."""
        if kept.repeats and self._hears_all:
            self._repeats()
        return kept

    def _left_out(self, kept: Kept) -> bool:
        """Whether its words are none for this chat."""
        return kept.repeats and not self._hears_all

    @staticmethod
    def _stands(
        artifact: Artifact, *, untold: bool = False, made: Made | None = None, wanted: str | None = None
    ) -> str:
        said = f"{artifact.artifact_id}, {places_in_words(artifact.places)}" if untold else line_of(artifact)
        parts = [f"Done: {said}. It stands there now, with an Undo below your answer."]
        if not isinstance(page := artifact.shows, Page):
            parts.append(
                "Tell your person in one short sentence where it is and what it shows, like “It's on Today now, a "
                "number from 1 to 100.”, in their language, without ids or tools and without what can't be done."
            )
            return " ".join(parts)
        if made is not None and made.looks:
            parts.append(f"hz read it: {heard_of(made.looks)}.")
        if once := made.once if made is not None else []:
            parts.append(
                f"{', '.join(once)} stays as it was read now, with its time on the card: they said yes only for this "
                "time, so hz can't look again or watch it by itself. Say that it shows how it was now; with Always on "
                "that card it could stay up to date."
            )
        if artifact.places == [_CHAT]:
            read = any(each.read is not None and each.name not in once for each in page.data)
            to = f"do=change, widget={artifact.artifact_id}, place=today{', every=3600' if read else ''}"
            what = "on Today or up to date later" if read else "on Today later"
            parts.append(f"If they want it {what}, it is this same one: {to}.")
        if not page.data:
            parts.append("It reads nothing, so there is nothing to renew: say nothing of updating or of where from.")
        if does := goes_on(page):
            parts.append(f"hz does by itself from now on: {does} No job and no wake_me is needed for it.")
        parts += heard_of_rules(made.page, made.reworded) if made is not None else []
        if made is not None and made.asks:
            parts.append(f"This waits for your person's press on the card below your answer: {'; '.join(made.asks)}.")
        if wanted in {"today", "top", "both"} and not {"today", "top"} & set(artifact.places):
            parts.append(
                "It is not there yet: below it is a button “Put it on Today” for your person to press. Say so."
            )
        parts.append(
            "Tell your person in one or two short sentences what it is, where it stands and what goes on by itself, in "
            "their language, without ids or tools. Say Today (Heute in German), "
            "never About page. Don't repeat its numbers."
        )
        return " ".join(parts)

    def _listed(self) -> str:
        kept = self._journal.kept(self._session)
        if not kept:
            return "You have made no widget yet."
        return "\n".join(
            f"- {each.artifact.artifact_id}: left out here: it may repeat your person's own data"
            if self._left_out(each)
            else f"- {line_of(self._hear(each).artifact)}"
            for each in kept
        )


def _sized(said: str | None, now: Size) -> Size | None:
    sizes = get_args(Size)
    if said in {"bigger", "smaller"}:
        at = sizes.index(now) + (1 if said == "bigger" else -1)
        return cast("Size", sizes[max(0, min(at, len(sizes) - 1))])
    return cast("Size | None", said)


def shows_in_words(shows: Shows) -> str:  # noqa: C901, PLR0911 - one for each kind
    """What a widget shows, in a few words."""
    match shows:
        case RandomNumber(low=low, high=high):
            return f"a random number from {low} to {high}"
        case Countdown():
            return f"the time left until {day_and_clock(shows.until)}"
        case Notes(tag=tag):
            which = f" with #{tag.lstrip('#')}" if tag else ""
            of = {"count": "how many notes there are", "latest": f"the latest {min(shows.many, 8)} notes"}
            return of.get(shows.view, f"how many notes were written on each of the last {shows.many} days") + which
        case Dates(many=many):
            return f"the next {many} dates of the calendar"
        case Report():
            return "the latest report of a job"
        case File(path=path):
            return f"the file {path}"
        case GivenValue():
            return f"“{shows.value} {shows.unit}".strip() + "”"
        case GivenList(lines=lines):
            return f"a list of {len(lines)}"
        case Page():
            goes = goes_on(shows)
            what = ", ".join(each.name for each in shows.data) or "no data"
            return f"a page with {what}" + (f" ({goes})" if goes else "")
        case GivenLine(points=points):
            return f"a line of {len(points)} values, the last {points[-1].value:g}"


def _read_by(artifact: Artifact) -> set[str]:
    """The tools a page takes its values from."""
    page = artifact.shows
    return {value.read.tool for value in page.data if value.read is not None} if isinstance(page, Page) else set()


def _data_of(page: Page) -> str:
    """The values and rules of a page as the tool takes them, for the model to change."""
    data = [
        {"name": each.name, "tool": each.read.tool, "args": each.read.args, "pick": each.read.pick}
        if each.read is not None
        else {"name": each.name, **({"rows": each.rows} if each.rows is not None else {"own": True})}
        for each in page.data
    ]
    rules = [{"value": each.value, each.way: each.limit, "do": each.do} for each in page.rules]
    return json.dumps({"data": data, "rules": rules}, ensure_ascii=False)


def places_in_words(places: list[Place]) -> str:
    """Where it stands, in a few words."""
    return _IN_WORDS[tuple(place for place in get_args(Place) if place in places)]


def line_of(artifact: Artifact) -> str:
    """One artifact in one line, for the model."""
    return (
        f"{artifact.artifact_id}, “{artifact.title}”: {shows_in_words(artifact.shows)}, "
        f"{places_in_words(artifact.places)}, size {artifact.size}"
    )
