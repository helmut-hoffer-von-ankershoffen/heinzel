"""What a person can do in a chat here from another workspace of theirs, and nothing else (ADR 0243).

A list of what is allowed, so a new operation is refused by itself. Each line names the parameter that says whose chat
it is about, and only the Heinzel the errand is for counts. What is a yes for longer than now, a right, a setting or a
file on this computer is not on it: that is decided where the Heinzel lives. A no to it can come from anywhere.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, cast

STREAM: Final = "stream/"
CHAT: Final = "heinzel/chat"
ANSWER: Final = "heinzel/answer-chat"
CARDS: Final = "system/runner/chat/"
ONLY_THERE: Final = "This is decided where the Heinzel lives"
NOT_ITS_OWN: Final = "This is not about the Heinzel of this chat"
_LONGEST_QUERY: Final = 4_000


@dataclass(frozen=True, slots=True)
class _Way:
    """One operation: whose chat it is about, and the parameters it may have beside that."""

    method: str
    whose: str
    takes: frozenset[str]


def _get(*takes: str, whose: str = "session_id") -> _Way:
    return _Way("GET", whose, frozenset(takes))


def _post(*takes: str, whose: str = "session_id") -> _Way:
    return _Way("POST", whose, frozenset(takes))


_WAYS: Final[Mapping[str, _Way]] = {
    # The talk, and what a page draws of it.
    "heinzel/session": _get("cursor", "limit"),
    "heinzel/tool-activity": _get("cursor", "limit"),
    "heinzel/input-snapshot-history": _get("cursor", "limit"),
    "heinzel/chat-turn-state": _get("request_id"),
    "heinzel/chat-turn-steps": _get("turn_id"),
    "heinzel/files": _get("unsent"),
    "heinzel/file-view": _get("file", "page", "large"),
    "heinzel/made-file": _get("file"),
    "heinzel/artifacts": _get(),
    "heinzel/artifact-value": _get("artifact_id"),
    "heinzel/changes": _get(),
    "heinzel/answer-done": _get("turn_id"),
    "heinzel/jobs": _get(),
    "heinzel/workflow": _get(),
    "heinzel/data-rights": _get(),
    "heinzel/web-searches": _get(),
    "heinzel/level": _get(),
    f"{CARDS}heinzel-actions": _get(whose="durable_session"),
    # What the person says and stops.
    CHAT: _post("request_id", "message", "when_busy", "about"),
    ANSWER: _post("request_id"),
    "heinzel/stop-chat-turn": _post("request_id"),
    "heinzel/abandon-chat-turn": _post("request_id", "acknowledge_uncertain", "expected_status"),
    # Their press on a card of this chat, for this once.
    "heinzel/answer-data-question": _post("question", "answer"),
    "heinzel/answer-web-search": _post("question", "answer"),
    "heinzel/answer-ask": _post("ask_id", "digest", "yes"),
}
_PRESSES: Final[Mapping[str, frozenset[str]]] = {
    f"{CARDS}confirm": frozenset({"session", "action", "again", "seen"}),
    f"{CARDS}decline": frozenset({"session", "action"}),
    f"{CARDS}recover": frozenset({"session", "action"}),
}
"""The presses on a prepared action: they name the card, and the card says whose it is."""
FOR_ONCE: Final = frozenset({"mail", "tracker", "ui.browser"})
"""The modules of hz whose cards do one thing for this once, as those of plugins and connected servers do."""
PARTS_OF_HZ: Final = frozenset(
    {"ai", "document", "graph", "heinzel", "org", "report", "shot", "suggest", "system", "team", "ui", "work"}
)
"""All the others, each with what is below it: their cards run a command there, or set something of that hz or of its
Heinzels. `web/src/api/there.ts` has both lists for the page."""


@dataclass(frozen=True, slots=True)
class Here:
    """What only the workspace of the Heinzel knows; the one that asks checks without it."""

    cards: Callable[[str], Mapping[str, str]]
    """The cards of a Heinzel, each as CHAT/ID, and the module whose operation it runs."""


def stays(module: str) -> bool:
    """Whether a card that runs an operation of this module is pressed only where the Heinzel lives."""
    return module not in FOR_ONCE and (not module or module.partition(".")[0] in PARTS_OF_HZ)


def _said(body: bytes) -> dict[str, Any] | None:
    try:
        said: object = json.loads(body) if body else {}
    except (ValueError, RecursionError):
        return None
    return cast("dict[str, Any]", said) if isinstance(said, dict) else None


def refusal(  # noqa: PLR0911, PLR0913, PLR0917 - every part of a request, and one reason for each
    heinzel: str, method: str, path: str, query: Mapping[str, str], body: bytes, here: Here | None = None
) -> str | None:
    """Why this can't be done from another workspace; None when it can."""
    operation = path.removeprefix(STREAM)
    if operation not in {path, ANSWER}:
        return ONLY_THERE
    if sum(len(name) + len(value) for name, value in query.items()) > _LONGEST_QUERY:
        return ONLY_THERE
    if (takes := _PRESSES.get(operation)) is not None:
        return _press_refused(heinzel, method, operation, query, body, takes, here)
    way = _WAYS.get(operation)
    if way is None or method != way.method:
        return ONLY_THERE
    if (method == "GET" and body) or (method == "POST" and query):
        return ONLY_THERE
    said = dict[str, Any](query) if method == "GET" else _said(body)
    if said is None or not said.keys() <= way.takes | {way.whose}:
        return ONLY_THERE
    if said.get(way.whose) != heinzel:
        return NOT_ITS_OWN
    if operation == "heinzel/answer-data-question" and said.get("answer") not in {"once", "no"}:
        return ONLY_THERE
    if operation == "heinzel/answer-ask" and said.get("yes") is not False:
        return ONLY_THERE  # each kind of these questions is about something that stays: a right, a job, a setting
    return None


def _press_refused(  # noqa: PLR0913, PLR0917 - every part of a request
    heinzel: str,
    method: str,
    operation: str,
    query: Mapping[str, str],
    body: bytes,
    takes: frozenset[str],
    here: Here | None,
) -> str | None:
    """Why a press on a prepared action does not count; None when it does."""
    if method != "POST" or body or not query.keys() <= takes:
        return ONLY_THERE
    chat, action = query.get("session", ""), query.get("action", "")
    if operation.endswith("/confirm") and not query.get("seen"):
        return ONLY_THERE  # a yes from elsewhere always says what its person saw
    if here is None:
        return None
    if (runs := here.cards(heinzel).get(f"{chat}/{action}")) is None:
        return NOT_ITS_OWN
    if operation.endswith("/confirm") and stays(runs):
        return ONLY_THERE
    return None


__all__ = [
    "ANSWER",
    "CARDS",
    "CHAT",
    "FOR_ONCE",
    "NOT_ITS_OWN",
    "ONLY_THERE",
    "PARTS_OF_HZ",
    "STREAM",
    "Here",
    "refusal",
    "stays",
]
