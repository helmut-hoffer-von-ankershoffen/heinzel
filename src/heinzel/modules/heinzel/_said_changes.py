"""The words around a change in a chat: what stands now and when it runs next, or what one press would do (ADR 0198).

hz's own line stands before the answer, in the words of the Heinzel's page and in one line, with the Undo below it:
“Helga is on again: every 2 hours from 07:00 to 22:00. Next: 19:00.” The model hears it, so it does not say it again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_times", "heinzel.modules.heinzel._job_unread"]

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._job_unread import unmarked

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._job_models import HeinzelAsk
    from heinzel.modules.heinzel._other_models import OtherHeinzel

_QUOTED: Final = 200
"""How much of a text hz repeats when it says what is different."""
_HARD: Final = {"quick": "quickly", "normal": "normally", "thorough": "thoroughly"}
"""How hard a job thinks, as the page of the Heinzel says it."""
_NOTHING_MORE: Final = "Done."
NAMELESS: Final = "This Heinzel"
"""What hz calls one whose name can't be read, or may not be heard in its chat."""
_ONCE: Final = f"don't say it again. If they asked for nothing else, your whole answer is the word “{_NOTHING_MORE}”"
SAID: Final = f"Your person reads exactly this from hz, right above your answer, with an Undo: {_ONCE}"
"""What the model hears with the line."""
SAID_FOR_GOOD: Final = f"Your person reads exactly this from hz, right above your answer: {_ONCE}"
"""The same where the change is in no list of changes, so that there is no Undo to speak of."""


def within(who: str) -> str:
    """Who it is about, in the middle of a sentence."""
    return f"{who[0].lower()}{who[1:]}" if who == NAMELESS else who


def one_press(will_be: str) -> str:
    """What the model hears with a card that changes something: its answer is what `will_be`, and then the press."""
    return (
        "Nothing is different before the person presses the button on it; words in the chat are no yes. The card says "
        "everything, so describe neither it nor its button. Answer in one or two short sentences, in the person's "
        f"language, like “{will_be}. One press and it counts.” A Heinzel is never he or she: say its name, or it."
    )


def would(name: str, ask: "HeinzelAsk", other: "OtherHeinzel") -> str:
    """What would be after a yes to a card about another Heinzel, with the times that stand on it.

    `name`: as this chat said it. The saved name may be a stranger's words.
    """
    if other.state == "retire":
        return f"{name} would retire, and you can bring it back on its page"
    job = other.job or ask.was
    runs = when_in_words(job.when) if job is not None else ""
    if other.state is not None:
        what = "take a break" if other.state == "pause" else "start again"
        return f"{name} would {what}" + (f": {runs}" if runs and other.state == "resume" else "")
    if ask.was is not None and job is not None and ask.was.when != job.when:
        return f"{runs[:1].upper()}{runs[1:]}"
    return f"{name} would do that from the next time on"


def without_repeating(answer: str) -> str:
    """The model's answer below hz's line: nothing, when it is the one word it was told to say then."""
    return "" if answer.strip() == _NOTHING_MORE else answer


def quoted(text: str, start: int = 0) -> str:
    """A text as hz repeats it, from `start`: its first words, and none of its marks."""
    said, more = text[start : start + _QUOTED].strip(), len(text) > start + _QUOTED
    if more and not text[start + _QUOTED].isspace():
        said = said.rpartition(" ")[0] or said  # never half a word
    return f"“{'… ' if start else ''}{unmarked(said)}{' …' if more else ''}”"


def _now_and_before(label: str, old: str, new: str) -> str:
    """A text that is another one now, and what it was, both from shortly before the first letter that differs.

    So that a line added at the end of a long one is seen too.
    """
    old, new = (" ".join(each.split()) for each in (old, new))
    at = next((n for n, (a, b) in enumerate(zip(old, new, strict=False)) if a != b), min(len(old), len(new)))
    start = 0 if at < _QUOTED // 2 else max(old.rfind(" ", 0, at) + 1, at - _QUOTED // 2)
    said = f"{label}: {_stop(quoted(new, start))}"
    return f"{said} Before: {_stop(quoted(old, start))}" if old else said


def _stop(words: str) -> str:
    """Quoted words at the end of a sentence: with a full stop, unless they have their own."""
    return words if words.endswith((".”", "!”", "?”")) else f"{words}."


def soon(moment: datetime, now: datetime) -> str:
    """A time to come where the person is: “19:00”, “tomorrow at 07:00”, “Monday at 07:00” or “1 February at 07:00”."""
    there = moment.astimezone()
    days = (there.date() - now.astimezone().date()).days
    if days == 0:
        return f"{there:%H:%M}"
    day = "tomorrow" if days == 1 else f"{there:%A}" if 0 < days < 7 else f"{there.day} {there:%B}"  # noqa: PLR2004 - a week
    return f"{day} at {there:%H:%M}"


def role_line(name: str, old: str, new: str) -> str:
    """What it is there for now; empty when that is what it was."""
    other = "something else" if old else "this"
    return "" if old == new else _now_and_before(f"{unmarked(name)} is there for {other} now", old, new)


def job_line(name: str, before: "StandingJob", now: "StandingJob", *, only: bool) -> str:
    """What is different about a job; empty when nothing is. `only`: the Heinzel has no other, so its name says it."""
    old, new, moment = before.job, now.job, datetime.now(UTC)
    who, runs = unmarked(name) if only else quoted(new.title), when_in_words(new.when)
    said = list[str]()
    if before.paused is not now.paused:
        said.append(f"{who} is paused." if now.paused else f"{who} is on again: {runs}.")
    if old.when != new.when and (now.paused or before.paused is now.paused):
        said.append(f"{who} runs {runs} now." if not now.paused else f"Its times once it is on again: {runs}.")
    if said and not now.paused and (due := next_time(new.when, moment)) is not None:
        said.append(f"Next: {soon(due, moment)}.")
    if old.title != new.title:
        said.append(f"The job {quoted(old.title)} is called {_stop(quoted(new.title))}")
    if old.task != new.task:
        said.append(_now_and_before(f"{who} does something else now", old.task, new.task))
    was, thinks = (getattr(each, "thinking", None) for each in (old, new))  # an older hz in memory has no such field
    if was != thinks:
        said.append(
            f"{who} thinks {_HARD[thinks]} now."
            if thinks in _HARD
            else f"How hard {within(who)} thinks is up to hz again."
        )
    if old.today is not new.today:
        said.append(f"{who} is {'on Today now' if new.today else 'no longer on Today'}.")
    return " ".join(said)
