"""What is different about a Heinzel, in hz's own lines, and how one looks, in words (ADR 0220).

One line for each thing, for the chat where the person asked: a new Heinzel, a new name, another look, a job that came
or went. The lines about a changed job and about what one is there for are those of `_said_changes`. They speak German
or English like the person's last message.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._with_sound",
]

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Final, get_args

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_model import runs_line
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._said_changes import SAID, job_line, quoted, role_line, soon, without_repeating
from heinzel.modules.heinzel._said_language import Called, language_of, times
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from heinzel.modules.heinzel._two_places import by_whose_clock, on_the_clock, person_zone
from heinzel.modules.heinzel._with_sound import rings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._change_models import HeinzelChange
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._personal_profile import PersonalProfile

_ONLY_A_DAY: Final = (
    " Did your person want only one day different, and not a rest from everything? Then this was wrong: call "
    "heinzel_change again now with state resume and one_day."
)
"""Said after a pause: today's run is gone with it too."""
_GERMAN: Final = {
    "{who} is new here: {title}, {runs}.": "{who} ist neu dabei: {title}, {runs}.",
    "{who} does this too now: {title}, {runs}.": "{who} macht jetzt auch das: {title}, {runs}.",
    "{who} does this no more: {title}, {runs}.": "{who} macht das nicht mehr: {title}, {runs}.",
    "Next: {soon}.": "Als Nächstes: {soon}.",
    "{who} makes a sound with its notifications now.": "{who} macht bei Mitteilungen ab jetzt einen Ton.",
    "{old} is called {who} now.": "{old} heißt jetzt {who}.",
    "{who} looks different now: {look}.": "{who} sieht jetzt anders aus: {look}.",
    "{who} goes by these tags now: {tags}.": "{who} hat jetzt diese Stichworte: {tags}.",
    "{who} has no tags now.": "{who} hat jetzt keine Stichworte.",
    "{who} is retired. You can bring it back.": "{who} ist im Ruhestand. Du kannst {who} zurückholen.",
    "{who} is back. Its jobs stay paused until you start them.": "{who} ist wieder da. Die Aufgaben pausieren, bis du "
    "sie startest.",
    "{who} is back.": "{who} ist wieder da.",
    "Undone: {what} is gone.": "Rückgängig gemacht: {what} ist weg.",
    "Undone: {what} is there again.": "Rückgängig gemacht: {what} ist wieder da.",
    "Undone: {what} is as it was before.": "Rückgängig gemacht: {what} ist wie vorher.",
    "The last change is undone.": "Die letzte Änderung ist rückgängig gemacht.",
}
"""These lines in German, by the English ones. A Heinzel is never he or she."""
_LOOKS: Final[dict[str, dict[str | None, tuple[str, str]]]] = {
    "hat": {
        None: ("the usual hat", "die übliche Mütze"),
        "red": ("a red hat", "Mütze in Rot"),
        "rust": ("a rust-coloured hat", "Mütze in Rostrot"),
        "ochre": ("an ochre hat", "Mütze in Ocker"),
        "green": ("a green hat", "Mütze in Grün"),
        "teal": ("a teal hat", "Mütze in Türkis"),
        "blue": ("a blue hat", "Mütze in Blau"),
        "purple": ("a purple hat", "Mütze in Lila"),
        "slate": ("a grey hat", "Mütze in Grau"),
    },
    "shirt": {
        None: ("the usual shirt", "das übliche Hemd"),
        "green": ("a green shirt", "Hemd in Grün"),
        "blue": ("a blue shirt", "Hemd in Blau"),
        "purple": ("a purple shirt", "Hemd in Lila"),
        "red-brown": ("a red-brown shirt", "Hemd in Rotbraun"),
        "ochre": ("an ochre shirt", "Hemd in Ocker"),
        "teal": ("a teal shirt", "Hemd in Türkis"),
        "slate": ("a grey shirt", "Hemd in Grau"),
        "rose": ("a pink shirt", "Hemd in Rosa"),
    },
    "beard": {
        None: ("a beard as its age has it", "Bart nach Alter"),
        "none": ("no beard", "kein Bart"),
        "short": ("a short beard", "kurzer Bart"),
        "medium": ("a medium beard", "mittellanger Bart"),
        "long": ("a long beard", "langer Bart"),
    },
    "age": {
        "baby": ("a baby, without a hat", "ein Baby, ohne Mütze"),
        "young": ("young", "jung"),
        "grown": ("grown up", "erwachsen"),
        "old": ("old", "alt"),
    },
    "build": {
        "slim": ("slim", "schlank"),
        "regular": ("neither slim nor round", "weder schlank noch rund"),
        "round": ("round", "rundlich"),
    },
    "hat_kind": {
        None: ("a pointed hat", "Zipfelmütze"),
        "pointed": ("a pointed hat", "Zipfelmütze"),
        "bobble": ("a knitted hat with a bobble", "Bommelmütze"),
        "cap": ("a peaked cap", "Schirmmütze"),
        "straw": ("a straw hat", "Strohhut"),
        "top-hat": ("a top hat", "Zylinder"),
        "none": ("no hat on", "ohne Hut"),
    },
    "hair": {
        None: ("hair as its age has it", "Haar nach Alter"),
        "blond": ("blond hair", "blondes Haar"),
        "ginger": ("red hair", "rotes Haar"),
        "brown": ("brown hair", "braunes Haar"),
        "black": ("black hair", "schwarzes Haar"),
        "grey": ("grey hair", "graues Haar"),
        "white": ("white hair", "weißes Haar"),
    },
    "hair_style": {
        None: ("short hair", "kurzes Haar"),
        "short": ("short hair", "kurzes Haar"),
        "long": ("long hair", "langes Haar"),
        "curls": ("curls", "Locken"),
        "braids": ("braids", "Zöpfe"),
    },
    "pattern": {
        None: ("a plain shirt", "Hemd ohne Muster"),
        "plain": ("a plain shirt", "Hemd ohne Muster"),
        "stripes": ("a striped shirt", "gestreiftes Hemd"),
        "dots": ("a dotted shirt", "gepunktetes Hemd"),
        "checks": ("a checked shirt", "kariertes Hemd"),
    },
    "trousers": {
        None: ("the usual trousers", "die übliche Hose"),
        "green": ("green trousers", "Hose in Grün"),
        "blue": ("blue trousers", "Hose in Blau"),
        "purple": ("purple trousers", "Hose in Lila"),
        "red-brown": ("red-brown trousers", "Hose in Rotbraun"),
        "ochre": ("ochre trousers", "Hose in Ocker"),
        "teal": ("teal trousers", "Hose in Türkis"),
        "slate": ("grey trousers", "Hose in Grau"),
        "rose": ("pink trousers", "Hose in Rosa"),
        "red": ("red trousers", "Hose in Rot"),
        "brown": ("brown trousers", "Hose in Braun"),
        "black": ("black trousers", "Hose in Schwarz"),
    },
    "boots": {
        None: ("the usual boots", "die üblichen Stiefel"),
        "green": ("green boots", "Stiefel in Grün"),
        "blue": ("blue boots", "Stiefel in Blau"),
        "purple": ("purple boots", "Stiefel in Lila"),
        "red-brown": ("red-brown boots", "Stiefel in Rotbraun"),
        "ochre": ("ochre boots", "Stiefel in Ocker"),
        "teal": ("teal boots", "Stiefel in Türkis"),
        "slate": ("grey boots", "Stiefel in Grau"),
        "rose": ("pink boots", "Stiefel in Rosa"),
        "red": ("red boots", "Stiefel in Rot"),
        "brown": ("brown boots", "Stiefel in Braun"),
        "black": ("black boots", "Stiefel in Schwarz"),
    },
}
"""Every part of a look, in English and in German. A test holds it to what `HeinzelAppearance` knows."""
_ACCESSORIES: Final[dict[str, tuple[str, str]]] = {
    "umbrella": ("an umbrella", "Regenschirm"),
    "sunglasses": ("sunglasses", "Sonnenbrille"),
    "glasses": ("glasses", "Brille"),
    "scarf": ("a scarf", "Schal"),
    "feather": ("a feather", "Feder"),
}
NOT_DRAWN: Final = (
    "That is all there is to choose. `hat` is the hat's colour, on a straw hat its band; a baby has no hat. "
    "There is no skirt or dress, no jewellery, no flower or bell or other thing on the hat but a feather, no picture "
    "or writing on a shirt, no pet. If they wish for something that isn't here, take the nearest there is and say in "
    "one short sentence what you left out."
)
"""What nobody can wear yet; the renderer (`web/src/components/heinzel.ts`) has no part for it."""


def _choices(name: str) -> "list[JsonValue]":
    """What `HeinzelAppearance` takes for one part, without the nothing that stands for the usual."""
    found = list[str]()
    for each in get_args(HeinzelAppearance.model_fields[name].annotation) or ():
        kind = getattr(each, "__value__", each)  # `Cloth` has a name of its own, and its colours stand behind that
        found += [str(one) for one in get_args(kind) or (kind,) if isinstance(one, str)]
    return [*dict.fromkeys(found)]


def look_schema(says: str) -> "dict[str, JsonValue]":
    """How a tool takes a look: every part that can be drawn."""
    parts: dict[str, JsonValue] = {name: {"type": "string", "enum": _choices(name)} for name in _LOOKS}
    parts["accessories"] = {
        "type": "array",
        "items": {"type": "string", "enum": [*_ACCESSORIES]},
        "description": "All it carries; an empty list takes everything off.",
    }
    return {
        "type": "object",
        "properties": parts,
        "additionalProperties": False,
        "description": f"{says} {NOT_DRAWN}",
    }


SEEN: Final = {"hat": "red", "shirt": "green"}
"""What the usual parts look like where no theme draws them otherwise (`HATS`, `SHIRTS` in `heinzel.ts`)."""
_USUAL: Final = {"hat_kind": "pointed", "hair_style": "short", "pattern": "plain"}
"""What a part is where nobody chose; said only when it is another, or was."""
_BEARDS: Final = {"baby": "none", "young": "none", "grown": "short", "old": "long"}
"""The beard each age has where nobody chose one (`BY_AGE` in `heinzel.ts`)."""
_HAIRS: Final = {"baby": "blond", "old": "white"}
"""The hair of an age that is one of the colours to choose (`HAIRS` there); young and grown have one of their own."""


def never_seen(today: HeinzelAppearance, part: str) -> str:
    """Why nobody can see this part on one that looks like `today`, whatever is wished for it; empty if they can."""
    if today.age == "baby" and part in {"beard", "hat", "hat_kind"}:
        return "A baby has no beard and no hat, so none was put on: that takes another age."
    if part == "hat" and today.hat_kind == "none":
        return "Without a hat on, a hat's colour can't be seen, so it was left out: that takes a hat_kind with it."
    return ""


def worn_already(today: HeinzelAppearance, part: str, value: "JsonValue") -> bool:
    """Whether a wished part looks as it does today, in every theme: what nobody chose is drawn in its usual way."""
    if part == "accessories" and isinstance(value, list):
        return sorted(map(str, value)) == sorted(today.accessories)
    of_age = _BEARDS if part == "beard" else _HAIRS if part == "hair" else _USUAL
    usual = of_age.get(part if of_age is _USUAL else today.age)
    return usual is not None and value == usual and getattr(today, part) is None


def part_words(name: str, value: str, language: str = "") -> str:
    """One part of a look as `_changes` writes it, in hz's words; empty when hz can't draw that."""
    at = 1 if language == "German" else 0
    if name == "accessories":
        worn = [] if value == "none" else value.split(", ")
        return (", ".join(_ACCESSORIES[each][at] for each in worn) if {*worn} <= {*_ACCESSORIES} else "") or (
            "" if worn else ("nothing beside it", "nichts dabei")[at]
        )
    key = name.replace(" ", "_")
    kinds = _LOOKS.get(key, {})
    chosen = SEEN.get(key) if value == "as in hz" else value
    return kinds[chosen][at] if chosen in kinds else ""


def _parts(look: HeinzelAppearance) -> dict[str, str | None]:
    return {name: getattr(look, name) or _USUAL.get(name) for name in _LOOKS}


def _worth_a_word(name: str, value: str | None) -> bool:
    """Whether a whole look is told with it: the parts that came later only where somebody chose one."""
    return value != _USUAL.get(name) if name in _USUAL else value is not None or name in {"hat", "shirt", "beard"}


def look_words(look: HeinzelAppearance, language: str = "", *, beside: HeinzelAppearance | None = None) -> str:
    """How it looks; `beside`: only what is not like this one."""
    at = 1 if language == "German" else 0
    was = _parts(beside) if beside is not None else {}
    said = [
        _LOOKS[name][value][at] if value in _LOOKS[name] else str(value)
        for name, value in _parts(look).items()
        if (_worth_a_word(name, value) if beside is None else value != was[name])
    ]
    wears = [*look.accessories]
    if beside is None or set(wears) != set(beside.accessories):
        said += [_ACCESSORIES[each][at] if each in _ACCESSORIES else each for each in wears]
        gone = [each for each in (beside.accessories if beside is not None else []) if each not in wears]
        without = "ohne" if at else "without"
        said += [f"{without} {_ACCESSORIES[each][at] if each in _ACCESSORIES else each}" for each in gone]
    return ", ".join(said)


def _say(language: str, line: str, **parts: str) -> str:
    return (_GERMAN[line] if language == "German" else line).format(**parts)


@dataclass(frozen=True, slots=True)
class Stand:
    """How one Heinzel stands at a moment."""

    profile: "PersonalProfile"
    role: str
    jobs: "Mapping[str, StandingJob]" = field(default_factory=dict[str, "StandingJob"])
    retired: bool = False


_LONGEST_PAUSE: Final = 366
"""In days."""
_DAYS: Final = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def with_a_doubt(said: str, state: str | None) -> str:
    """`said` with what to do if only one day was meant, after a pause that counts already and waits on no card."""
    return f"{said}{_ONLY_A_DAY}" if state == "pause" and said.startswith("Done") else said


def until_when(words: str, now: datetime | None = None) -> datetime:
    """When a pause ends: “Monday”, “tomorrow”, “Monday 14:00”, “14:00”, “2026-12-28” or “2026-12-28 14:00”.

    A day alone is its begin, on the person's clock.

    Raises:
        HeinzelError: If that is no time, or none that is still to come; the text is for the model.
    """
    zone = person_zone()
    here = (now or datetime.now(UTC)).astimezone(zone)
    said = " ".join(words.casefold().replace(" at ", " ").split())
    day, _, clock = said.partition(" ")
    if ":" in day and "-" not in day:
        day, clock = "today", day
    ahead = {"today": 0, "tomorrow": 1} | {
        name: (number - here.weekday() - 1) % 7 + 1 for number, name in enumerate(_DAYS)
    }
    try:
        if day in ahead:
            date, at = here.date() + timedelta(days=ahead[day]), time.fromisoformat(clock or "00:00")
            until = on_the_clock(datetime.combine(date, at), zone)
        else:
            until = datetime.fromisoformat(said.upper())
            until = until.astimezone(zone) if until.tzinfo else on_the_clock(until, zone)
    except ValueError:
        until = here
    if not here < until < here + timedelta(days=_LONGEST_PAUSE):
        msg = "pause_until is a day or a time to come, such as Monday, tomorrow 14:00 or 2026-12-28"
        raise HeinzelError(msg)
    return until


def past(words: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The time somebody asks about, from its begin to before its end: “yesterday”, “last week”, “since Monday”.

    Raises:
        HeinzelError: If hz can't tell; the text is for the model.
    """
    zone = person_zone()
    here = (now or datetime.now(UTC)).astimezone(zone)
    said = " ".join(words.casefold().replace("the ", "").split())
    day, since = said.removeprefix("since ").removeprefix("last ").removeprefix("on "), said.startswith("since ")
    today, long = here.date(), 1
    if day == "week":
        begins = today - timedelta(days=today.weekday() + 7)
        long = 7
    elif day == "this week":
        begins, since = today - timedelta(days=today.weekday()), True
    elif day in {"today", "yesterday"}:
        begins = today - timedelta(days=day == "yesterday")
    elif day in _DAYS:
        back = (today.weekday() - _DAYS.index(day)) % 7
        begins = today - timedelta(days=back or (7 if said.startswith("last ") else 0))
    else:
        try:
            begins = date.fromisoformat(f"{day}-01" if re.fullmatch(r"\d{4}-\d{2}", day) else day)
        except ValueError:
            msg = "`when` is a time that was, such as today, yesterday, Monday, last week, since Monday or 2026-12-22"
            raise HeinzelError(msg) from None
        if len(day) == len("2026-12"):
            long = ((begins + timedelta(days=31)).replace(day=1) - begins).days
    start = on_the_clock(datetime.combine(begins, time()), zone)
    ends = here if since else min(here, on_the_clock(datetime.combine(begins + timedelta(days=long), time()), zone))
    if start > here:
        msg = "That time is still to come, so nobody has done anything in it"
        raise HeinzelError(msg)
    return start, ends


def change_line(change: "HeinzelChange") -> str:
    """A change of one in one line; of a look, the parts that are different."""
    look = next((part.now for part in change.parts if part.what == "look"), "")
    return f"{change.line} ({look})" if look else change.line


_UNDONE: Final = {"made": "Undone: {what} is gone.", "removed": "Undone: {what} is there again."}


def undone_line(what: str, kind: str, language: str) -> str:
    """What was taken back, and how it is now; without a name where the chat may not hear it. `kind`: of the change."""
    if not what:
        return _say(language, "The last change is undone.")
    return _say(language, _UNDONE.get(kind, "Undone: {what} is as it was before."), what=quoted(what, language))


def _job(language: str, line: str, who: str, job: "StandingJob") -> str:
    """One line about a job that came or went; of one that came its next time while it is on, and what it runs on."""
    runs = times(language, by_whose_clock(when_in_words(job.job.when)))
    said, now = _say(language, line, who=who, title=quoted(job.job.title, language), runs=runs), datetime.now(UTC)
    if line.startswith("{who} does this no more"):
        return said
    if rings(job.job):
        said += f" {_say(language, '{who} makes a sound with its notifications now.', who=who)}"
    if not job.paused and (due := next_time(job.job.when, now)) is not None:
        said += f" {_say(language, 'Next: {soon}.', soon=times(language, soon(due, now)))}"
    on = runs_line(getattr(job.job, "runs_on", None), language)  # an older hz in memory has no such field
    return f"{said} {on}" if on else said


def new_lines(name: str, now: Stand) -> list[str]:
    """What hz says of a Heinzel that has just been made."""
    language = language_of(name)
    return [_job(language, "{who} is new here: {title}, {runs}.", unmarked(name), job) for job in now.jobs.values()]


def tags_line(name: str, tags: list[str]) -> str:
    """What one goes by from now on."""
    language, who = language_of(name), unmarked(name)
    if not tags:
        return _say(language, "{who} has no tags now.", who=who)
    return _say(language, "{who} goes by these tags now: {tags}.", who=who, tags=", ".join(tags))


def lines(before: Stand, now: Stand, language: str, *, words: bool = True) -> list[str]:
    """What is different about one Heinzel; empty when nothing is.

    `words`: also what it is there for and what its jobs say, which `JobTools` tells of the Heinzel itself.
    """
    name = Called(now.profile.name, language)
    who, said = unmarked(name), list[str]()
    if now.retired and not before.retired:
        return [_say(language, "{who} is retired. You can bring it back.", who=who)]
    if before.retired and not now.retired:
        paused = any(job.paused for job in now.jobs.values())
        line = "{who} is back. Its jobs stay paused until you start them." if paused else "{who} is back."
        said.append(_say(language, line, who=who))
    if before.profile.name != now.profile.name:
        said.append(_say(language, "{old} is called {who} now.", who=who, old=unmarked(before.profile.name)))
    look, was = now.profile.appearance, before.profile.appearance
    if look != was:
        said.append(
            _say(language, "{who} looks different now: {look}.", who=who, look=look_words(look, language, beside=was))
        )
    if words and (role := role_line(name, before.role, now.role)):
        said.append(role)
    for job_id, job in now.jobs.items():
        if job_id not in before.jobs:
            said.append(_job(language, "{who} does this too now: {title}, {runs}.", who, job))
        elif words and (line := job_line(name, before.jobs[job_id], job, only=len(now.jobs) == 1)):
            said.append(line)
    gone = [job for job_id, job in before.jobs.items() if job_id not in now.jobs]
    return [*said, *(_job(language, "{who} does this no more: {title}, {runs}.", who, job) for job in gone)]


def left_to_say(answer: str, said: list[str]) -> str:
    """The model's answer without the lines hz has just said above it, for some models write them down once more."""
    if not said:
        return answer
    rest = [line for line in without_repeating(answer).splitlines() if line.strip() not in said]
    return "\n".join(rest).strip()


def once_said(heard: list[str]) -> str:
    """What several steps of one change say to the model, with what they all say said once, at the end."""
    said = " ".join(each.replace(SAID, "").strip() for each in heard)
    return f"{said} {SAID}" if any(SAID in each for each in heard) else said


def turned(values: list[str], by: int) -> list[str]:
    """The same values, begun `by` places further on."""
    at = by % len(values)
    return [*values[at:], *values[:at]]
