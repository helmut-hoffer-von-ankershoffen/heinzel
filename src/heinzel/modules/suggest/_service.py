"""File a suggestion as an issue: its words, its place, and its picture once the issue is there."""

__lazy_modules__ = ["heinzel.modules.suggest._picture"]

import contextlib
import re
import unicodedata

from heinzel import HeinzelError, Issue, NotSupportedError, Tracker, __version__, clean_text
from heinzel.modules.suggest._models import TITLE_LENGTH, Followed, Kind, Place, Suggested
from heinzel.modules.suggest._picture import picture_type

LABEL = "from-hz"
"""Marks every issue that was pointed at in Heinzel."""
TYPES: dict[Kind, str] = {"wish": "feature", "bug": "bug"}
"""The tracker's `type` field for each kind (ADR 0178)."""
DONE = frozenset({"done", "closed", "fixed", "resolved", "completed", "released"})
"""What a tracker calls an issue that is done; closed under any other word, it is not: "Not planned" stays that."""
STANDS = {
    "": "Not started yet",
    "open": "Not started yet",
    "new": "Not started yet",
    "todo": "Not started yet",
    "to do": "Not started yet",
    "backlog": "Not started yet",
    "in progress": "Being worked on",
    "started": "Being worked on",
    "doing": "Being worked on",
    "in review": "Being checked",
    "review": "Being checked",
    "blocked": "Stuck",
    "deferred": "Set aside for now",
    "on hold": "Set aside for now",
}
"""What the usual words of trackers for an open issue mean for the one who sent it; any other word is shown as it is."""
OUTCOME_LENGTH = 300
"""The most characters of what was done: it stands in a notice."""
_SENTENCE_END = re.compile(r"(?<=[.!?])\s|\n")


def one_line(text: str) -> str:
    """`text` on one line, without control and invisible characters."""
    return " ".join(clean_text(text).split())


def is_done(issue: Issue) -> bool:
    """Whether the tracker closed the issue as done, not for another reason."""
    return issue.closed_at is not None and one_line(issue.state).casefold() in DONE


def outcome_of(issue: Issue) -> str | None:
    """What the tracker says was done, or why not, as one short sentence; none while the issue is open."""
    said = one_line(issue.outcome or "") if issue.closed_at is not None else ""
    if len(said) > OUTCOME_LENGTH:
        said = f"{said[: OUTCOME_LENGTH - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')}…"
    if said and said[-1] not in ".!?…":
        said += "."
    return said or None


def standing(shown: Followed) -> str:
    """How a suggestion stands, in plain words; a word of the tracker's that `STANDS` lacks is shown as it is."""
    if shown.done:
        return f"Done, in {one_line(shown.released_in)}" if shown.released_in else "Done"
    words = one_line(shown.state.replace("_", " "))
    if shown.closed_at is None and (plain := STANDS.get(words.casefold())):
        return plain
    return words[:1].upper() + words[1:] or "Closed"


def title_of(text: str) -> str:
    """The first sentence of `text`, at most `TITLE_LENGTH` characters, cut between words.

    Raises:
        HeinzelError: If there is no letter or digit to make a title of.
    """
    sentence = one_line(_SENTENCE_END.split(clean_text(text).strip(), maxsplit=1)[0])
    if not any(unicodedata.category(character)[0] in "LN" for character in sentence):
        msg = "Say in a few words what should be different."
        raise HeinzelError(msg)
    if len(sentence) <= TITLE_LENGTH:
        return sentence.removesuffix(".")
    cut = sentence[: TITLE_LENGTH - 1]
    whole = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return f"{whole.rstrip(' ,;:-')}…"


def body_of(text: str, place: Place) -> str:
    """The issue's text: what the person wrote, then where it was and how the app looked there."""
    along = {
        "Page": place.page,
        "Element": place.element,
        "Version": __version__,
        "Window": place.window,
        "Look": place.theme,
    }
    facts = [f"- {name}: {line}" for name, value in along.items() if value and (line := one_line(value))]
    return "\n".join([clean_text(text).strip(), "", *facts])


def file_suggestion(  # noqa: PLR0913, PLR0917 - the suggestion's parts, then where and for whom it is filed
    tracker: Tracker, project: str, actor: str, kind: Kind, title: str, body: str, picture: bytes | None
) -> tuple[Issue, Suggested]:
    """Create the issue, then attach the picture; an issue whose picture failed stays and says so.

    Raises:
        HeinzelError: If the picture is no picture (nothing is filed then), or the tracker refused the issue.
    """
    named = picture_type(picture) if picture is not None else None
    issue = _create(tracker, project, actor, kind, title, body)
    if picture is None or named is None:
        return issue, Suggested(key=issue.key, title=issue.title, url=issue.url, picture="none")
    name, media_type = named
    try:
        tracker.attach(issue.key, name, picture, media_type, actor)
    except Exception as exc:  # noqa: BLE001 - the issue is there: whatever the adapter raises, it stays and says so
        problem = one_line(str(exc)) if isinstance(exc, HeinzelError) else "the tracker did not take it"
        _say_missing(tracker, issue.key, actor, problem)
        return issue, Suggested(key=issue.key, title=issue.title, url=issue.url, picture="missing", problem=problem)
    return issue, Suggested(key=issue.key, title=issue.title, url=issue.url, picture="attached")


def _create(tracker: Tracker, project: str, actor: str, kind: Kind, title: str, body: str) -> Issue:  # noqa: PLR0913, PLR0917 - the issue's parts
    """Create the issue with its type; a tracker that takes no fields gets the kind as a label only."""
    labels = [LABEL, kind]
    try:
        return tracker.create(project, title, body, actor, labels, fields={"type": TYPES[kind]})
    except NotSupportedError:
        # Refused before it reached the adapter (ADR 0178), so nothing was created; the label still says the kind.
        return tracker.create(project, title, body, actor, labels)


def _say_missing(tracker: Tracker, key: str, actor: str, problem: str) -> None:
    """Leave a note in the issue that its picture is missing; the person is told either way."""
    with contextlib.suppress(Exception):  # the answer says it too: a second failure changes nothing for the person
        tracker.note(key, f"The picture is missing: {problem}", actor)
