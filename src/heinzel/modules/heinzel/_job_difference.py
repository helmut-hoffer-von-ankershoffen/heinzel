"""What hz itself says under an answer in which a Heinzel changed itself: old and new, in hz's words (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
]

from typing import Final

from heinzel.modules.heinzel._job_journal import StandingJob
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_unread import unmarked

_QUOTED: Final = 200
"""How much of a job's words hz repeats when it says what it changed."""


def _quoted(text: str, start: int = 0) -> str:
    said, more = text[start : start + _QUOTED].strip(), len(text) > start + _QUOTED
    if more and not text[start + _QUOTED].isspace():
        said = said.rpartition(" ")[0] or said  # never half a word
    return f"“{'… ' if start else ''}{unmarked(said)}{' …' if more else ''}”"


def _stop(quoted: str) -> str:
    """`quoted` at the end of a sentence: with a full stop, unless the words in it have their own."""
    return quoted if quoted.endswith((".”", "!”", "?”")) else f"{quoted}."


def _two(old: str, new: str) -> tuple[str, str]:
    """Two texts as hz repeats them: from shortly before the first letter that differs.

    So that a line added at the end of a long one is seen too.
    """
    old, new = (" ".join(each.split()) for each in (old, new))
    at = next((n for n, (a, b) in enumerate(zip(old, new, strict=False)) if a != b), min(len(old), len(new)))
    start = 0 if at < _QUOTED // 2 else max(old.rfind(" ", 0, at) + 1, at - _QUOTED // 2)
    return _quoted(old, start), _quoted(new, start)


def other_role(old: str, new: str) -> str:
    """What is different about what it is there for, in hz's words; empty when nothing is."""
    if old == new:
        return ""
    was, now = _two(old, new)
    return f"Saved. What this Heinzel is there for is different now: {_stop(now)}" + (
        f" Before: {_stop(was)}" if old else ""
    )


def difference(before: StandingJob, now: StandingJob) -> str:
    """What is different about a job, old and new, in hz's words; empty when nothing is."""
    old, new = before.job, now.job
    lines = [
        f"- {what}: {_stop(is_now)} Before: {_stop(was)}"
        for what, was, is_now in (
            ("Name", _quoted(old.title), _quoted(new.title)),
            ("Times", when_in_words(old.when), when_in_words(new.when)),
            ("Task", *_two(old.task, new.task)),
            ("Thinking", *(getattr(each, "thinking", None) or "as hz chooses" for each in (old, new))),
            ("On Today", *("yes" if each.today else "no" for each in (old, new))),
            ("State", *("paused" if each.paused else "on" for each in (before, now))),
        )
        if was != is_now
    ]
    return "\n".join([f"Saved. The job {_quoted(old.title)} is different now:", "", *lines]) if lines else ""
