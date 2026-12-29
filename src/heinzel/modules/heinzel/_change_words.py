"""The words of a change of a Heinzel: what each thing is called, and one line for what is different (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._look_now",
    "heinzel.modules.heinzel._look_words",
]

from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._change_models import What
from heinzel.modules.heinzel._look_now import last_dress
from heinzel.modules.heinzel._look_words import look_words

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import HeinzelAppearance

_SHORT: Final = 120
NOTHING: Final = (None, "")
HAS: Final["dict[str, tuple[What, ...]]"] = {
    "role": ("role",),
    "profile": ("name", "look"),
    "job": ("title", "when", "task", "tell", "with_sound", "thinking", "runs_on", "skill", "setup", "today", "state"),
    "entry": ("title", "when", "task", "tell", "skill", "state"),
    "talk": ("model", "effort"),
    "artifact": ("called", "shows", "place", "size", "order", "every", "native"),
    "tags": ("tags",),
    "named": ("called", "reach", "where"),
}
"""What there is of each thing, for a record whose words can't be read any more."""
SHOWN: Final["tuple[What, ...]"] = tuple(
    dict.fromkeys(("role", "name", "look", "tags", *HAS["job"], *HAS["talk"], *HAS["artifact"], *HAS["named"]))
)
TELLS: Final = {
    "needs-you": "a notification when something needs you",
    "every-time": "a notification every time",
    "never": "no notifications",
}
THINKS: Final = {
    None: "as deep as hz finds right for it",
    "quick": "quickly",
    "normal": "neither quickly nor for long",
    "thorough": "thoroughly",
}


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _SHORT else f"{text[: _SHORT - 1].rstrip()}…"


def joined(said: "list[str]") -> str:
    """Several of these lines in one: only the first begins like a sentence."""
    return "; ".join([*said[:1], *(each[:1].lower() + each[1:] for each in said[1:])])


def looks_of(look: "HeinzelAppearance", other: "HeinzelAppearance") -> str:
    """What somebody who sees both finds different about `look`."""
    return look_words(look, other, dress=last_dress())


def bit(what: What, now: tuple[Any, str], was: tuple[Any, str]) -> str:
    """What is different about one thing, in a few words; `now` and `was`: as it is kept, and in words."""
    there, words = bool(now[0]), now[1]
    if what == "look":
        look = looks_of(now[0], was[0])
        return look[:1].upper() + look[1:]
    said: dict[What, str] = {
        "role": f"There for: {_short(words)}" if there else "What it is there for was taken out",
        "name": f"Its name is {words}",
        "tags": f"Goes by the tags {words}" if there else "Goes by no tags any more",
        "title": f"called “{words}”",
        "task": "other words for what to do",
        "when": f"runs {words}",
        "tell": words,
        "with_sound": words,
        "thinking": f"thinks {words}",
        "skill": f"goes by the skill {words}" if there else "goes by no skill any more",
        "runs_on": f"runs on {words}",
        "setup": "other fixed words for its runs" if there else "no fixed words for its runs any more",
        "today": "stands on Today" if there else "not on Today any more",
        "state": words if there else "goes on",
        "model": f"Answers here with {words}",
        "effort": f"Effort of its answers here: {words.lower()}",
        "called": f"called “{words}”",
        "shows": f"shows {words}",
        "place": f"stands {words}",
        "size": f"{words} in size",
        "order": "another place on Today",
        "every": "how often it is new",
        "native": "another look on your devices",
        "reach": f"near is {words}",
        "where": words,
    }
    return said[what]


__all__ = ["HAS", "NOTHING", "SHOWN", "TELLS", "THINKS", "bit", "joined", "looks_of"]
