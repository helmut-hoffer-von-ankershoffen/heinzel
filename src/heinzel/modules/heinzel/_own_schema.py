"""How the model sees the one tool of its own schedule (ADR 0206, ADR 0258); `_own_tools` does what it says.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_html",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._rule_tool_words",
    "heinzel.modules.heinzel._senses_so",
    "heinzel.modules.heinzel._with_sound",
]

from typing import TYPE_CHECKING, Final, get_args

from heinzel.modules.heinzel._alert_html import MAX_HTML
from heinzel.modules.heinzel._job_models import Tell, Weekday
from heinzel.modules.heinzel._one_day import ONE_DAY
from heinzel.modules.heinzel._own_models import MAX_PROMPT, MAX_WHAT, Where
from heinzel.modules.heinzel._own_page_models import page_schema
from heinzel.modules.heinzel._rule_tool_words import rule_schema
from heinzel.modules.heinzel._senses_so import CONDITIONS
from heinzel.modules.heinzel._with_sound import SOUND

if TYPE_CHECKING:
    from pydantic import JsonValue

NAME: Final = "wake_me"
_DESCRIPTION: Final = (
    "Your own schedule: hz wakes you at these times with your own words, also when nobody is here. Use it when you "
    "yourself shall look, do, ask or say something later, again and again, or when something becomes so, like “look "
    "every hour until six”, “remind me tomorrow at 9” or “ask me every morning”, or as soon as a web page changes, "
    "says something or is down (page). Do it even if you can't see the thing yourself, like a washing machine: ask "
    "your person each time, with tell every-time, and say so. It counts at once. "
    "For an hourly push with a joke (stündlich eine Push-Nachricht mit einem Witz), add every_minutes 60, tell "
    "every-time, where phone. In prompt ask yourself to write a fresh joke as the report each time. hz sends it. "
    "Before you speak of your schedule, list it. “Just tomorrow at 8 instead” is change with one_day: every other day "
    "stays. The times of a job you have are heinzel_change. To customize an alert or timer your person has already "
    "authorized, use do screen."
)
NOBODY_HOME: Final = "net away"
"""Without a network no wake-up reaches the AI, so the promise to say so could not be kept."""


def schema(runs: "dict[str, JsonValue]") -> "dict[str, JsonValue]":
    """The tool; `runs`: what an entry wakes on (`_job_judged`), empty where its AI names no models."""

    def text(said: str, **more: "JsonValue") -> "JsonValue":
        return {"type": "string", **more, "description": said}

    fields: dict[str, JsonValue] = {
        "do": {"type": "string", "enum": ["add", "change", "pause", "resume", "drop", "list", "screen"]},
        "entry": text(
            "Which one, by its id from list; not with add. What your person paused, resume only when they ask you to."
        ),
        "screen": {
            "type": "object",
            "description": "Customize an alert or timer already authorized in this chat. Use do screen without "
            "screen to list their IDs. Then do screen with entry and the complete screen. {} restores defaults.",
            "properties": {
                "detail": text("Optional extra line shown in the alert.", maxLength=160),
                "counters": {
                    "type": "array",
                    "maxItems": 4,
                    "description": "Interactive numbers on this alert. A button adds by default, or sets a number. "
                    'Example: [{"label":"Glasses","buttons":[{"label":"Drink","by":1},'
                    '{"label":"Reset","mode":"set","by":0}]}]. '
                    "Counts last through snoozes. No commands or approvals.",
                    "items": {
                        "type": "object",
                        "required": ["label", "buttons"],
                        "additionalProperties": False,
                        "properties": {
                            "label": text("What is counted", maxLength=36),
                            "start": {"type": "integer", "minimum": -1000000, "maximum": 1000000},
                            "buttons": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 4,
                                "items": {
                                    "type": "object",
                                    "required": ["label", "by"],
                                    "additionalProperties": False,
                                    "properties": {
                                        "label": text("Short button name", maxLength=36),
                                        "mode": {"type": "string", "enum": ["add", "set"]},
                                        "by": {"type": "integer", "minimum": -10000, "maximum": 10000},
                                    },
                                },
                            },
                        },
                    },
                },
                "html": text(
                    "Optional static HTML fragment: tables, sections, inline SVG charts and base64 PNG/JPEG images. "
                    "Use balanced tags and plain CSS properties in style attributes or a style block. "
                    "Keep a plain summary in detail. No links, scripts, forms, CSS functions or resource URLs.",
                    maxLength=MAX_HTML,
                ),
                "show_open": {"type": "boolean", "description": "Show Open (default true)."},
                "choose_snooze": {"type": "boolean", "description": "Offer 5, 10, 15 or 30 minutes (default false)."},
            },
            "additionalProperties": False,
        },
        "what": text(
            f"With add: what you do then, in your person's language, 8 words, never over {MAX_WHAT} letters, without "
            "when, for hz adds that: “looks whether the washing is done”, “asks what you are grateful for”.",
            maxLength=MAX_WHAT,
        ),
        "prompt": text(
            "With add: the words you wake with. You will know only these and the time, so say all of it: what to do, "
            "how it is now, what to tell your person. Your person can read them.",
            maxLength=MAX_PROMPT,
        ),
        "every_minutes": {
            "type": "integer",
            "minimum": 5,
            "maximum": 1440,
            "description": "60: every full hour. Day and night, unless from and to say otherwise.",
        },
        "from": text("With every_minutes: the first time of each day, like 08:00."),
        "to": text("With from: the last time of each day, like 22:00."),
        "at": {"type": "array", "items": {"type": "string"}, "description": "Instead: clock times, like 07:00."},
        "days": {
            "type": "array",
            "items": {"type": "string", "enum": list(get_args(Weekday))},
            "description": "Only on these days; leave it out for every day.",
        },
        "one_day": ONE_DAY,
        "starts": text("The first day, like 2027-01-05, when it doesn't begin at once."),
        "every_weeks": {
            "type": "integer",
            "minimum": 1,
            "maximum": 8,
            "description": "With days: 2 for every second week, counted from starts, else from its next time.",
        },
        "of_month": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Instead of days, with at: days of each month, like 1, 15, last (its last day), first mon, "
            "last fri, last workday. 31 is also the last day of a shorter month. Never check the calendar in prompt.",
        },
        "not_on": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Days it leaves out, like holidays, as 2027-02-02; with change, all of them anew.",
        },
        "once": text(
            "Instead: one moment, like 2027-01-04T15:30; then it is over, with all its other times. Never for one day "
            "that is different: that is one_day."
        ),
        "it_is": {
            "type": "string",
            "enum": [each for each in CONDITIONS if each != NOBODY_HOME],
            "description": "Instead of times: hz watches without you and wakes you when this turns so, like “tell me "
            "when it rains”. from, to, days and until say when it watches; times 1: only the first time.",
        },
        **page_schema(),
        "rule": rule_schema(),
        "until": text(
            "When all of it ends, like 2027-01-04T18:00, or a last day, like 2027-01-04. “Until six” is today at six. "
            "With change, empty: it has no end any more."
        ),
        "times": {
            "type": "integer",
            "minimum": 0,
            "description": "Or it ends after so many times. With change, 0: any number.",
        },
        "ends_when": text(
            "Only if your person named an end that is no time, like “until the parcel is there”: exactly these words "
            "of theirs. When you wake and it is so, you may drop it then; without this only they end it. Empty: none.",
            maxLength=MAX_WHAT,
        ),
        "tell": {
            "type": "string",
            "enum": list(get_args(Tell)),
            "description": "every-time: what you write then goes to your person as a notification; for a reminder, a "
            "question or a greeting. needs-you: only when you have something for them; for looking at something.",
        },
        "where": {
            "type": "string",
            "enum": list(get_args(Where)),
            "description": "Where that notification comes, only when your person said so: “push notification”, "
            "“Push-Nachricht” or “on my phone” is phone. Otherwise leave it out and hz picks where it comes.",
        },
        "with_sound": SOUND,
        "skill": text(
            "The skill whose steps you go by each time, by its name; then prompt says in one sentence what for. "
            "Empty: none any more."
        ),
        "paused_until": text("With pause: when it goes on by itself, if they said so."),
        "why": text("With pause, drop or change: why, in a few words your person reads."),
        **runs,
    }
    takes: JsonValue = {
        "type": "object",
        "properties": fields,
        "additionalProperties": False,
        "required": ["do"],
    }
    judged = f" An add always says {', '.join(runs)}; a change only to wake on another one, then all of them."
    return {"name": NAME, "description": f"{_DESCRIPTION}{judged if runs else ''}", "schema": takes}


__all__ = ["NAME", "NOBODY_HOME", "schema"]
