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

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

_SAYS: Final = (
    "Instead of times: hz watches by itself, without you, and runs this when something becomes so, like “when it is "
    "freezing at home or at work”. A wish about time alone, like “every weekday at 8”, is a schedule and never a rule. "
    'when is one comparison, or {"all": […]}, {"any": […]}, {"not": …}, one inside the other. A comparison says of '
    'and one of more, less, is, is_not: {"of": "degrees", "at": "home", "less": 0, "back": 2}. back: once so, it '
    "stays so until the value is past this, so a trembling number wakes you once. within: it counts only so many "
    "minutes after it turned so, 10 to 120. at: a place your person named, here (where they are) or workspace; "
    "each place is a comparison of its own. of: "
)
_PLAIN: Final = (
    "weather (dry, rain, snow, storm), degrees (in °C), light (true: the sun is up), sun (dawn, day, dusk, night), "
    'clock ("more": "20:00"), weekday (mon to sun, weekday, weekend), part_of_day (morning, afternoon, evening, '
    "night), each at a place; near (true or false) and distance (km) at a named place; mac_busy, network, on_battery "
    "(true or false), battery (percent)"
)
_THEN: Final = (
    '. “When I leave home” is near home is false; “when I leave home or work” is {"not": {"any": [near home, near '
    "work]}}. hz tries the rule at once and says what each part says now and what is odd about it: mend it yourself, "
    "and ask your person only for a place or a number that is truly missing. Say in your words what you will watch; "
    "show the expression only if they ask."
)
_FORMS: Final = 3000
"""How many bytes the forms of all kinds with words of their own may take: they are in every chat."""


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


__all__ = ["SAME_RULE", "rule_schema", "tried"]
