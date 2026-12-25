"""Whether the person's own message asks for a change, word by word (ADR 0198).

Once words from outside are in a chat, a change of the Heinzel waits on a card, for hz can't tell whose wish it is. What
the person has just written themselves is their wish: a time they named, words they wrote. So this looks at letters and
digits only, never at the sense. What it does not find in the message is not theirs, and the change waits on its card.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from difflib import SequenceMatcher
from typing import Final

from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen

_STEM: Final = 5
"""Two words with as many first letters in common are one: “answer” and “answers”."""
_TIME: Final = re.compile(r"(?<!\d)(\d{1,2})(?:[:.h](\d{2}))?(?!\d)")
_HOURS: Final = 12


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def wrote(message: str, old: str, new: str) -> bool:
    """Whether every word that is new in the text, and every one that is gone from it, stands in the message."""
    theirs = {word[:_STEM] for word in _words(message)}
    before, after = _words(old), _words(new)
    touched = [
        word
        for what, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
        if what != "equal"
        for word in (*before[a:b], *after[c:d])
    ]
    return bool(touched) and all(word[:_STEM] in theirs for word in touched)


def _named(message: str) -> set[str]:
    """Every clock time the message may mean: “7”, “7:30”, and in the evening."""
    return {
        f"{each % 24:02d}:{minute or '00'}"
        for hour, minute in _TIME.findall(message)
        for each in (int(hour), int(hour) + _HOURS)
    }


def _times(message: str, old: JobWhen, new: JobWhen) -> bool:
    if old.days != new.days:
        return False
    if new.every_minutes is not None:
        return str(new.every_minutes) in re.findall(r"\d+", message)
    return set(new.times) - set(old.times) <= _named(message) and new.times != old.times


def asks_for(message: str, old: HeinzelJob, new: HeinzelJob) -> bool:
    """Whether the message names all that is different between two states of a job."""
    if (old.tell, old.today) != (new.tell, new.today):
        return False
    return all(
        (
            old.when == new.when or _times(message, old.when, new.when),
            *(was == now or wrote(message, was, now) for was, now in ((old.title, new.title), (old.task, new.task))),
        )
    )
