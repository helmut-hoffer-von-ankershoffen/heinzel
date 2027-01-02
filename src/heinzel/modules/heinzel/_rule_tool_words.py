"""How a Heinzel writes a rule: the words for its tools, the same for its own schedule and for a job (ADR 0264).

The form of a comparison stands with its source (`Source.how`), so a new kind of source brings its own words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_trial",
]

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_sources import KINDS, WITH_WORDS, kind_of
from heinzel.modules.heinzel._rule_trial import Tried, try_rule
from heinzel.spec._place import from_outside

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._session_crud import SessionCrud

FACT_READ: Final = "fact_read"


def offers_facts(*, run: bool, kernel: "Kernel | None", hears_all: bool, rights: "TurnDataRights | None") -> bool:
    """Only an attended, private chat may ask for a fact, while rules are on."""
    from heinzel.modules.heinzel._rule_runs import switched_on  # noqa: PLC0415 - the runner uses the chat tools

    return (
        not run
        and kernel is not None
        and hears_all
        and getattr(rights, "attended", False) is True
        and not from_outside()
        and switched_on()
    )


def fact_schema() -> "dict[str, JsonValue]":
    """The one-off read, including discovery without any arguments."""
    plain: list[JsonValue] = [word for word in KINDS if word not in WITH_WORDS]
    return {
        "name": FACT_READ,
        "description": (
            "Look up a job trigger fact right now. For “How far am I from home?” use of=distance, at=home. "
            "For a file, tool, variable, program or local judge use the same of object as a rule. "
            "Call with no arguments to discover all sources. This reads once and sets no job."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "of": {"anyOf": [{"type": "string", "enum": plain}, {"type": "object"}]},
                "at": {"type": "string", "description": "A named place, here or workspace, for a fact about a place."},
            },
            "additionalProperties": False,
        },
    }


_SAYS: Final = (
    "Instead of times: hz watches by itself, without you, and runs this when something becomes so, like “when it is "
    "freezing at home or at work”. “When …” or “if …” about what can become so is such a wish: set it now, also when "
    "it is not so yet; to look once yourself or to ask whether you should is no answer. So is “track”, “log” or "
    "“note down when I …”: hz notices each time and tells you the hour, so never ask them for times; prompt then "
    "says to write a line into a Markdown in Files each time, and to compute there what they want to know from it. "
    'For every change between dry, rain, snow and storm use {"when":{"of":"weather","changes":true}} alone, '
    'with optional "at":"home" inside when. It runs once per observed change after the first reading. To keep a '
    "shared log and publish, put both actions in prompt with the requested file and #topic, e.g. “Use own_file "
    "with do weather to log in Weather.md and post to #weather.” Only publish if asked. "
    "Of a file they name you need no path and no columns first: write the rule with its name, and hz answers with "
    "what is there if something is missing. What a tool or a file can tell is watched by a rule, not by coming every "
    "few minutes. A wish about time alone, like “every weekday at 8”, is a schedule and never a rule; a time beside "
    'something else stands inside the rule. when is one comparison, or {"all": […]}, {"any": […]}, {"not": …}, one '
    "inside the other. In every comparison what hz looks at stands in of, beside one of more, less, is, is_not: "
    '{"of": "degrees", "at": "home", "less": 0, "back": 2}, {"of": "near", "at": "home", "is": false}, {"of": '
    '{"file": "todo.md", "take": "open"}, "more": 10}, {"of": {"program": "ffmpeg", "take": "runs"}, "is": true}. '
    "back: once so, it stays so until the value is past this number, not by so much: a trembling one wakes you once. "
    "Freezing, also when they say that they freeze, is less 0, back 2. within: it counts only so many minutes after "
    "it turned so, 10 to 120. at: a place by the name your person uses (hz knows theirs, so do not ask where one is: "
    "write it, and if it is missing hz says so), here (where they are) or workspace; each place is a comparison of "
    "its own. of: "
)
_PLAIN: Final = (
    "weather (dry, rain, snow, storm), degrees (in °C), light (true: the sun is up), sun (dawn, day, dusk, night), "
    'clock ("more": "20:00"), weekday (mon to sun, weekday, weekend), part_of_day (morning, afternoon, evening, '
    "night), each at a place; near (true or false) and distance (km) at a named place; mac_busy, network, on_battery "
    "(true or false), battery (percent)"
)
_THEN: Final = (
    '. “When I leave home and it rains” is {"all": [{"of": "near", "at": "home", "is": false, "within": 15}, {"of": '
    '"weather", "at": "home", "is": "rain"}]}: without within, rain hours after they left wakes you too. So it is '
    "with coming home. “When I leave home or work” is any of the two, each with its own within. “When I leave and "
    "when I come”, “when it breaks and when it is good again” is one task with wake both, never two, and without "
    'within. “Track when I leave and come home and to work” is one, too, each place once: {"any": [{"of": "near", '
    '"at": "home", "is": true}, {"of": "near", "at": "work", "is": true}]}, wake both: each time hz tells you above '
    "your prompt which place, left or reached, and when, so guess none of it. A commute, computed at each arrival, "
    "is the time since they left the other place: say that in prompt, too. hz tries the rule at once and says what "
    "each part says now and what is odd about it: mend it yourself, and ask your person only for a place or a number "
    "that is truly missing. Say in your words what you will watch; show the expression only if they ask."
)
_FORMS: Final = 3000
"""How many bytes the forms of all kinds with words of their own may take: they are in every chat."""


def fact_catalog() -> str:
    """All the source selectors, discovered without reading any of them."""
    plain = ", ".join(word for word in KINDS if word not in WITH_WORDS)
    forms = [kind_of(word).how for word in KINDS if word in WITH_WORDS]
    return (
        f"Properties: {plain}. For near and distance give at, a named place. "
        "For counts accumulated by a running rule, read that task. Object forms:\n" + "\n".join(forms)
    )


def rule_schema() -> "JsonValue":
    """The argument `rule` of a tool."""
    forms = [how for word in KINDS if word in WITH_WORDS and (how := kind_of(word).how)]
    beside = f"; or an object: {'; '.join(forms)}"[:_FORMS] if forms else ""
    return {
        "type": "object",
        "description": f"{_SAYS}{_PLAIN}{beside}{_THEN}",
        "properties": {
            "when": {"type": "object", "description": "What must be so."},
            "wake": {
                "type": "string",
                "enum": ["true", "false", "both"],
                "description": "Run when it becomes true (the default), when it stops being true, or each time.",
            },
        },
        "required": ["when"],
    }


SAME_RULE: Final["JsonValue"] = {
    "type": "object",
    "description": "Instead of times: it runs when something becomes so, as rule of wake_me says it: when and wake.",
    "properties": {
        "when": {"type": "object"},
        "wake": {"type": "string", "enum": ["true", "false", "both"]},
    },
    "required": ["when"],
}
"""The same for the tools beside that one, which stand in the same chat."""


def tried(kernel: "Kernel | None", crud: "SessionCrud", session: str, said: Mapping[str, Any]) -> Tried:
    """The rule a Heinzel wrote, tried once.

    Raises:
        HeinzelError: If it can't be watched here.
    """
    if kernel is None:
        msg = "hz can't watch for anything here; say so"
        raise HeinzelError(msg)
    return try_rule(kernel, crud, session, said, datetime.now(UTC))


__all__ = ["FACT_READ", "SAME_RULE", "fact_catalog", "fact_schema", "rule_schema", "tried"]
