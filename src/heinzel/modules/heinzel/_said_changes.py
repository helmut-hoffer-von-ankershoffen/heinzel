"""The words around a change in a chat: what stands now and when it runs next, or what one press would do (ADR 0198).

hz's own line stands before the answer, in the words of the Heinzel's page and in one line, with the Undo below it:
“Helga is on again: every 2 hours from 07:00 to 22:00. Next: 19:00.” The model hears it, so it does not say it again.
Of a text it quotes only what is different, and a few words more: a note that was added is one short line. It speaks the
language of the person's last message (`_said_language`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._look_now",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._with_sound",
]

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._job_model import in_words
from heinzel.modules.heinzel._job_setup import setup_of
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._look_now import last_dress
from heinzel.modules.heinzel._look_words import look_words
from heinzel.modules.heinzel._one_day import apart, left_today
from heinzel.modules.heinzel._said_language import (
    NAMELESS,
    NAMELESS_IN_GERMAN,
    language_of,
    quotation,
    say,
    times,
)
from heinzel.modules.heinzel._task_times import timeless
from heinzel.modules.heinzel._two_places import by_whose_clock, clock_of, theirs
from heinzel.modules.heinzel._with_sound import rings

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob, JobWhen
    from heinzel.modules.heinzel._other_models import OtherHeinzel

_FEW: Final = 3
"""How many times of today hz names that a pause leaves out; whoever pauses an hourly job knows it."""
_QUOTED: Final = 120
"""How much of a text hz repeats when it says what is different."""
_AROUND: Final = 3
"""So many words on both sides of a piece that was replaced are quoted with it: “at 7:00” says more than “7:00”."""
_NEAR: Final = 40
"""And no more letters than this on each side, so that a long word never hides the piece."""
_TELLS: Final = {
    "every-time": "{who} sends you a notification every time now.",
    "needs-you": "{who} sends you a notification only when something needs you now.",
    "never": "{who} sends you no notifications any more.",
}
"""When a job tells its person, in a sentence of its own."""
_HARD: Final = {"quick": "quickly", "normal": "normally", "thorough": "thoroughly"}
"""How hard a job thinks, as the page of the Heinzel says it."""
_NOTHING_MORE: Final = "Done."
_ONCE: Final = f"don't say it again. If they asked for nothing else, your whole answer is the word “{_NOTHING_MORE}”"
SAID: Final = f"Your person reads exactly this from hz, right above your answer, with an Undo: {_ONCE}"
"""What the model hears with the line."""
SAID_FOR_GOOD: Final = f"Your person reads exactly this from hz, right above your answer: {_ONCE}"
"""The same where the change is in no list of changes, so that there is no Undo to speak of."""


def within(who: str) -> str:
    """Who it is about, in the middle of a sentence."""
    return f"{who[0].lower()}{who[1:]}" if who in {NAMELESS, NAMELESS_IN_GERMAN} else who


def one_press(will_be: str) -> str:
    """What the model hears with a card that changes something: its answer is what `will_be`, and then the press."""
    return (
        "Nothing is different before the person presses the button on it; words in the chat are no yes. The card says "
        "everything, so describe neither it nor its button. Answer in one or two short sentences, in the person's "
        f"language, like “{will_be}. One press and it counts.” A Heinzel is never he or she: say its name, or it."
    )


def _later(value: object, field: str) -> Any:  # noqa: ANN401 - each has a type of its own
    """A field that came later: an hz that has replaced its files while it runs holds a class without it (ADR 0180).

    What was changed is saved by then, so the line that says it must not be where the turn ends.
    """
    return getattr(value, field, None)


def would(name: str, ask: "HeinzelAsk", other: "OtherHeinzel") -> str:
    """What would be after a yes to a card about another Heinzel, with the times that stand on it.

    `name`: as this chat said it. The saved name may be a stranger's words.
    """
    if other.state == "retire":
        return f"{name} would retire, and you can bring it back"
    if (new := _later(other, "itself")) is not None:
        look = look_words(new.look, new.was_look, dress=last_dress()) if new.look and new.was_look else ""
        parts = [
            *([f"be called {new.name}"] if new.name is not None else []),
            *([f"look different: {look}"] if look else []),
            *(["be there for what the card says"] if new.role is not None else []),
        ]
        return f"{name} would {' and '.join(parts)}"
    job = other.job or ask.was
    if _later(other, "job_is") is not None:
        more = f"one more job: {when_in_words(job.when)}" if job is not None else "one job less"
        return f"{name} would have {more}"
    runs = when_in_words(job.when) if job is not None else ""
    if other.state is not None:
        end = _later(other, "until")
        until = f" until {day_or_time(end)}" if end is not None else ", with no end set"
        what = f"take a break{until}" if other.state == "pause" else "start again"
        return f"{name} would {what}" + (f": {runs}" if runs and other.state == "resume" else "")
    if ask.was is not None and job is not None and ask.was.when != job.when:
        return f"{runs[:1].upper()}{runs[1:]}"
    return f"{name} would do that from the next time on"


def without_repeating(answer: str) -> str:
    """The model's answer below hz's line, without the one word it was told to say when it has nothing to add."""
    said = answer.strip()
    return said.removeprefix(_NOTHING_MORE).lstrip() if said.startswith(_NOTHING_MORE) else answer


def quoted(text: str, language: str = "", *, inside: bool = False, goes_on: bool = False) -> str:
    """A text as hz repeats it: its first words, and none of its marks.

    `inside`: something stands before it; `goes_on`: something comes after it.
    """
    text = text.strip(" ,;:")
    said, more = text[:_QUOTED].strip(), len(text) > _QUOTED
    if more and not text[_QUOTED].isspace():
        said = said.rpartition(" ")[0] or said  # never half a word
    return quotation(language, f"{'… ' if inside else ''}{unmarked(said)}{' …' if more or goes_on else ''}")


def _stop(words: str) -> str:
    """Quoted words at the end of a sentence: with a full stop, unless they have their own."""
    return words if words[:-1].endswith((".", "!", "?")) else f"{words}."


def _what_differs(old: str, new: str) -> tuple[list[str], list[str], int, int]:
    """The words of both texts, and how many are the same at their beginning and at their end.

    A sign behind a word counts for nothing: a list that goes on has a comma where its full stop was.
    """
    was, now = old.split(), new.split()
    before, after = ([word.strip(".,;:!?)“”„\"'") or word for word in each] for each in (was, now))
    most = min(len(was), len(now))
    head = next((n for n in range(most) if before[n] != after[n]), most)
    tail = next((n for n in range(most - head) if before[-1 - n] != after[-1 - n]), most - head)
    return was, now, head, tail


def _near(words: list[str]) -> int:
    """How many of the `words` right beside a piece are quoted with it: a few short ones."""
    return len(words) if len(" ".join(words)) <= _NEAR else 0


def _is_whole(words: list[str], head: int, tail: int) -> bool:
    """Whether the piece between is a sentence or a part of a list, which says something without its neighbours."""
    ends = tuple(".,;:!?)")
    return (not head or words[head - 1].endswith(ends)) and (not tail or words[-tail - 1].endswith(ends))


def _text_line(who: str, language: str, old: str, new: str, *, says: "_Says") -> str:
    """What is different about a text: what was added or left out, or what stands in the place of what.

    A single “never” in the middle says the opposite of what it seems to say alone: such a piece has its neighbours.
    """
    was, now, head, tail = _what_differs(old, new)
    gone, came = len(was) - head - tail, len(now) - head - tail
    before, after = _near(was[max(head - _AROUND, 0) : head]), _near(was[len(was) - tail :][:_AROUND])
    alone = not before + after
    if came and not gone and (alone or _is_whole(now, head, tail)):
        return say(language, says.added, who=who, new=_stop(quoted(" ".join(now[head : head + came]), language)))
    if gone and not came and (alone or _is_whole(was, head, tail)):
        return say(language, says.left_out, who=who, old=_stop(quoted(" ".join(was[head : head + gone]), language)))
    line, start, end = says.in_part, head - before, tail - after
    if head + tail < len(was) / 2:  # another text
        line, start, end = says.another, 0, 0
    parts = (each[start : len(each) - end] for each in (was, now))
    said = [quoted(" ".join(each), language, inside=start > 0, goes_on=end > 0) for each in parts]
    return say(language, line, who=who, old=_stop(said[0]), new=_stop(said[1]))


def soon(moment: datetime, now: datetime) -> str:
    """A time to come on the person's clock: “19:00”, “tomorrow at 07:00”, “Monday at 07:00”, “1 February at 07:00”.

    Where the clocks differ then, the workspace's stands behind it.
    """
    there = theirs(moment)
    days = (there.date() - theirs(now).date()).days
    if days == 0:
        return clock_of(moment)
    day = "tomorrow" if days == 1 else f"{there:%A}" if 0 < days < 7 else f"{there.day} {there:%B}"  # noqa: PLR2004 - a week
    return f"{day} at {clock_of(moment)}"


def runs_when(when: "JobWhen") -> str:
    """When a job runs, and whose clock that is on if yours and the workspace's differ (ADR 0251)."""
    return by_whose_clock(when_in_words(when))


def day_or_time(moment: datetime, now: datetime | None = None) -> str:
    """Until when: “14:00”, “tomorrow” or “Monday” where the day begins, else “Monday at 14:00”."""
    said = soon(moment, now or datetime.now(UTC))
    return said.partition(" at 00:00")[0]


def paused_in_words(until: datetime | None) -> str:
    """How a paused job stands."""
    return "paused" if until is None else f"paused until {day_or_time(until)}"


def paused_for_the_model(until: datetime | None) -> str:
    """The same for the model, which would make up an end where none is named."""
    return "paused, with no end set" if until is None else paused_in_words(until)


@dataclass(frozen=True, slots=True)
class _Says:
    """hz's lines about one kind of text."""

    added: str
    left_out: str
    in_part: str
    another: str


_ROLE: Final = _Says(
    added="{who} has noted: {new}",
    left_out="{who} leaves this out now: {old}",
    in_part="{who} goes by this now: {new} Before: {old}",
    another="{who} is there for something else now: {new} Before: {old}",
)
_TASK: Final = _Says(
    added="New for {who}: {new}",
    left_out="No longer for {who}: {old}",
    in_part="{who} does this differently now: {new} Before: {old}",
    another="{who} does something else now: {new} Before: {old}",
)


def role_line(name: str, old: str, new: str) -> str:
    """What it is there for now; empty when that is what it was."""
    who, language = unmarked(name), language_of(name)
    if old == new:
        return ""
    if not old:
        return say(language, "{who} is there for this now: {new}", who=who, new=_stop(quoted(new, language)))
    return _text_line(who, language, old, new, says=_ROLE)


def _pause_line(language: str, who: str, now: "StandingJob", runs: str) -> str:
    if not now.paused:
        return say(language, "{who} is on again: {runs}.", who=who, runs=runs)
    end = _later(now, "until")
    until = times(language, day_or_time(end)) if end is not None else ""
    said = [say(language, "{who} is paused until {until}." if until else "{who} is paused.", who=who, until=until)]
    # Nobody who says “until Wednesday” may be surprised that this evening is gone, too.
    left = left_today(partial(next_time, now.job.when), datetime.now(UTC), end)
    if 0 < len(left) <= _FEW:
        said.append(say(language, "So not at {left} today either.", left=", ".join(left)))
    return " ".join(said)


def _today_is_over(before: "StandingJob", now: "StandingJob", moment: datetime) -> bool:
    """Whether the times it had still held one for today and the new ones hold none, without the person saying so."""
    if before.paused or now.paused or apart(now.job.when).get(moment.astimezone().date()) == []:
        return False
    had, has = (left_today(partial(next_time, each.job.when), moment, None) for each in (before, now))
    return bool(had) and not has


def _how_lines(language: str, who: str, old: "HeinzelJob", new: "HeinzelJob") -> list[str]:
    """What it runs on, how hard it thinks and which skill it goes by, where that is different."""
    said = _runs_on_line(language, who, old, new)
    had, has = (getattr(each, "skill", None) for each in (old, new))
    if had != has:
        line = "{who} goes by the skill {skill} now." if has else "{who} no longer goes by the skill {skill}."
        said.append(say(language, line, who=who, skill=quoted(has or had or "", language)))
    if setup_of(old) != setup_of(new):
        said.append(say(language, "What stands fixed for each run of {who} is different now.", who=within(who)))
    return said


def _runs_on_line(language: str, name: str, old: "HeinzelJob", new: "HeinzelJob") -> list[str]:
    """What is different about its model or how hard it thinks; an older hz in memory has no such fields.

    It always names the job, also the only one: the Heinzel itself answers in the chat on what it had before.
    """
    whose = f"Der Job von {name}" if language == "German" else f"The job of {name}"
    who = quoted(new.title, language) if new.title != LEFT_OUT else whose  # its title may not be heard in this chat
    (was, had), (thinks, chosen) = ((getattr(e, "thinking", None), getattr(e, "runs_on", None)) for e in (old, new))
    if chosen is not None and had != chosen:
        return [say(language, "{who} runs on {model} now.", who=who, model=in_words(chosen, language))]
    if thinks in _HARD and was != thinks:
        return [say(language, "{who} thinks {hard} now.", who=who, hard=times(language, _HARD[thinks]))]
    if had != chosen:
        return [say(language, "What {who} runs on is up to this app again.", who=within(who))]
    return [say(language, "How hard {who} thinks is up to this app again.", who=within(who))] if was != thinks else []


def job_line(name: str, before: "StandingJob", now: "StandingJob", *, only: bool) -> str:
    """What is different about a job; empty when nothing is. `only`: the Heinzel has no other, so its name says it."""
    old, new, moment, language = before.job, now.job, datetime.now(UTC), language_of(name)
    who, runs = (
        unmarked(name) if only else quoted(new.title, language),
        times(language, runs_when(new.when)),
    )
    said = list[str]()
    if (before.paused, _later(before, "until")) != (now.paused, _later(now, "until")):
        said.append(_pause_line(language, who, now, runs))
    if old.when != new.when and (now.paused or before.paused is now.paused):
        line = "Its times once it is on again: {runs}." if now.paused else "{who} runs {runs} now."
        said.append(say(language, line, who=who, runs=runs))
    if old.when != new.when:  # the person sees what is gone, and “undo that” in the next message finds it
        said.append(say(language, "Before: {runs}.", runs=times(language, runs_when(old.when))))
        said += [say(language, "Nothing comes today any more.")] if _today_is_over(before, now, moment) else []
    if said and not now.paused and (due := next_time(new.when, moment)) is not None:
        said.append(say(language, "Next: {soon}.", soon=times(language, soon(due, moment))))
    if old.title != new.title:
        names = {"old": quoted(old.title, language), "new": _stop(quoted(new.title, language))}
        said.append(say(language, "The job {old} is called {new}", **names))
    if old.task != new.task and new.task != timeless(old.model_copy(update={"when": new.when}), old.when).task:
        said.append(_text_line(who, language, old.task, new.task, says=_TASK))
    if old.tell != new.tell:
        said.append(say(language, _TELLS[new.tell], who=who))
    if rings(old) is not rings(new) and new.tell != "never":  # without a notification nobody waits for a sound
        line = "{who} makes a sound with its notifications now." if rings(new) else "{who} makes no sound any more."
        said.append(say(language, line, who=who))
    said += _how_lines(language, who, old, new)
    if old.today is not new.today:
        said.append(say(language, "{who} is on Today now." if new.today else "{who} is no longer on Today.", who=who))
    return " ".join(said)
