"""How the model sees the four tools for all Heinzels (ADR 0220); what they do is in `_crew_tools`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._other_models",
]

from typing import TYPE_CHECKING, Final, cast

from pydantic import JsonValue

from heinzel.modules.heinzel._change_models import MAX_WHY
from heinzel.modules.heinzel._job_setup import FIELDS
from heinzel.modules.heinzel._job_tools import short
from heinzel.modules.heinzel._look_words import look_schema
from heinzel.modules.heinzel._other_models import MAX_ROLE

if TYPE_CHECKING:
    from collections.abc import Mapping

WHEN: Final = frozenset({"every_minutes", "from", "to", "at", "days", "one_day", "of_month", "not_after"})
"""What a wish says about the times of a job."""
JUDGED: Final = frozenset({"model", "version", "effort", "why_model"})
"""What a new job runs on (`_job_judged`)."""
_ITS_OWN: Final = frozenset({"title", "task", "tell", "today", "with_sound", "thinking", "skill"})
JOB: Final = WHEN | _ITS_OWN | FIELDS | JUDGED
"""What a wish says about a job."""
MOST: Final = 6
"""How many new ones one call, and one answer, can make."""
CREW_SAYS: Final = (
    "What your person wants to be different about you is heinzel_change without a name: what you are there for and how "
    "you are, your name, your look, your jobs. About another Heinzel it is heinzel_change with its name; but when "
    "they say you should tell, ask or write to one or to all, it is message_send with all they said, and each finds "
    "out itself what fits, so don't ask back for a time. What you yourself shall do later, at times or again and again "
    "is wake_me. For new Heinzels use heinzel_make, one call for all of them. Do these only when they ask for it, then "
    "at once and without asking back; an idea of your own you say in words (a skill is the exception: see "
    "skill_write). “Undo” or “take that back” is about the "
    "last change here, also when other messages came since: call heinzel_change with undo, or when the last thing was "
    "a skill, skill_write with undo, for without it nothing is "
    "taken back, and never say that it is. Who is there, how they are and what they "
    "did, also in other workspaces, only heinzel_list and heinzel_read know. Of your person's other computers you "
    "know only those connected in Settings, Workspaces (“Make a code” on one, “I have a code” on the other); of any "
    "other say that. For other ongoing work propose its "
    "contract with agent:propose if that is listed, before anything that depends on it. "
    "“How you look” beside a message is what your person sees of you; the newest such line counts. Asked about your "
    "hat, your hair or anything on you, name it with its colour from there, never as “the usual one”, and never say "
    "that you can't tell. “Make it blue” after that is a wish about that part: change your look at once. Asked how "
    "you are set, such as your AI, a limit or what you may read, look with heinzel_read and say the value; what only "
    "your person can change, say where. "
)
"""Part of what every turn of a chat hears."""
_LOOK_SAYS: Final = (
    "How it looks. Name only what changes, all of it in one call; the rest stays. “It” in “make it blue” is what you "
    "last talked about. For “surprise me” choose three or four parts yourself, each other than today."
)
_NEW_LOOK_SAYS: Final = (
    "How it looks; leave it out unless they said something about it, and hz gives each one a look of its own. A beard "
    "only for a man's name, like Otto, or if they said so."
)


def looking() -> list[dict[str, JsonValue]]:
    """The two tools that only look, as the model sees them."""
    return [
        short(
            "heinzel_list",
            "Every Heinzel of your person, you too, here and in the workspaces this one is connected to, such as their "
            "other computers: what each is there for, when it works, how it is and what it said last. One with another "
            "`workspace` lives there: only message_send reaches it, and it changes itself. With `about` only those it "
            "fits, like “who knows about cooking?”.",
            {"about": {"type": "string", "maxLength": 100, "description": "A word or two; leave it out for all."}},
        ),
        short(
            "heinzel_read",
            "One Heinzel word for word: what it is there for, how it looks with every colour, its mood, its tags, its "
            "jobs and how hard each thinks, what it may use and what it did lately. Without a name it is you, with "
            "the time now, what you can ask for and how you are set, each with where it is changed: your AI, your "
            "limits, what you may read and alert to, your folders and topics, what is off for you. With `when` it is "
            "what that one did then, from hz's own records with the times: its runs, what changed about it, whom it "
            "made or changed, its messages and its notes. What was said in its chat then is in transcript_search.",
            {
                "name": {"type": "string", "description": "Its name; leave it out for yourself."},
                "when": {
                    "type": "string",
                    "maxLength": 40,
                    "description": "For “what did it do last week?”: today, yesterday, Monday, last week, this week, "
                    "since Monday, 2026-12-22 or 2026-12.",
                },
            },
        ),
    ]


def properties(tool: "Mapping[str, JsonValue]") -> dict[str, JsonValue]:
    schema = cast("dict[str, JsonValue]", tool["schema"])
    return dict(cast("dict[str, JsonValue]", schema["properties"]))


def change_schema(job: dict[str, JsonValue], runs: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """The tool that changes one; `job`: what is said about a job of another one, as `_job_tools` has it.

    `runs`: what a new job runs on (`_job_judged`); empty where its AI names no models.
    """
    state, name = job.pop("state"), job.pop("name")
    whom = cast("dict[str, JsonValue]", name) | {"description": "Whom: what the person calls it. Leave it out for you."}
    title, task = (cast("dict[str, JsonValue]", job[each]) for each in ("title", "task"))
    job |= {
        "title": title,
        "task": task
        | {
            "description": "The whole task as it would be, word for word, with only the change they asked for. Read "
            "the task of today with heinzel_read first."
        },
    }
    also = f", and always with {', '.join(runs)}, which are for a new one alone" if runs else ""
    return short(
        "heinzel_change",
        "Change one Heinzel that is there: you yourself, or another one by its name. Use it for every wish like “wear "
        "a blue hat”, “take the glasses off”, “be shorter”, “call yourself Pip”, “Anton only until 15:00”, “tomorrow "
        "at 8 instead of 6”, “pause Helga”, “wake Helga up again” or “I don't need Anton any more”; never make a new "
        "one for that. Name only what changes, all of it in one call. What the person has just asked for here counts "
        "at once; if it has to wait on a card, the answer says so.",
        {
            "name": whom,
            "new_name": {"type": "string", "maxLength": 100, "description": "What it is called from now on."},
            "look": look_schema(_LOOK_SAYS),
            "role": {
                "type": "string",
                "maxLength": MAX_ROLE,
                "description": "What it is there for and how it is, such as its tone, in every answer and every run "
                "from now on: all of it, in your person's words, what stays of it and what is new. Not for a wish "
                "about this one answer, not for what is about one job, and not for a fact to remember.",
            },
            **job,
            **runs,
            "job_is": {
                "type": "string",
                "enum": ["new", "gone"],
                "description": f"new: one more job for it, with title, task and times{also}; "
                "gone: the job named in `job` "
                "goes. Leave it out for a change of a job it has.",
            },
            "state": state,
            "pause_until": {
                "type": "string",
                "maxLength": 40,
                "description": "Only with a pause that has an end: the day or time it starts again by itself, such as "
                "Monday, tomorrow, Monday 14:00 or 2026-12-28. A pause begins now and leaves out everything until "
                "then, also what is still to come today; if only one day is different, use one_day instead.",
            },
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 20,
                "description": "The words others find it by in heinzel_list, such as garden or invoices: all it has "
                "from now on; an empty list takes them away.",
            },
            "undo": {
                "type": "string",
                "maxLength": 100,
                "description": "For “undo”, “take that back”, “back to how you were” or “undo funnier”: `last` for "
                "what the last answer here changed, also with wake_me or by a press on a card, or the words they used "
                "for the one they mean, like `funnier`. hz finds it and puts back what was before. Only the part "
                "they name goes, and where more would go hz has you ask first.",
            },
            "why": {"type": "string", "maxLength": MAX_WHY, "description": "Why, in one sentence the person reads."},
        },
    )


def make_schema(one: dict[str, JsonValue], runs: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """The tool that makes new ones; `one`: what is said about one, as `_job_tools` has it; `runs` as above."""
    if runs:
        one.pop("thinking", None)
        one |= runs
    one["look"] = look_schema(_NEW_LOOK_SAYS)
    each: JsonValue = {
        "type": "object",
        "properties": one,
        "required": ["name", "role", "title", "task", *runs],
        "additionalProperties": False,
    }
    return short(
        "heinzel_make",
        "Make new Heinzels, not sub-Heinzels (those are the tool helper): each has a name and one job it does by "
        "itself, at its times, also when nobody "
        "is there. All that one message asks for go into one call. Use it when they ask for a "
        "Heinzel; what you yourself shall do again and again is wake_me, also when they say “you do it” or “you keep "
        "the list: ask me every evening”, for “you” is you and no new one; and what is about one that is there is "
        "heinzel_change. Don't ask back: "
        "choose what was not said. A reminder or a greeting tells every time. Each works for the first time at once. "
        "One that needs your person's data waits on a card for their yes. Its reports stand in its own chat, and on "
        "Today if they want that. Write every text in the language of your person's last message: English for an "
        "English one, wherever they are. If they want its reports in another one, the task says so.",
        {
            "heinzels": {
                "type": "array",
                "minItems": 1,
                "maxItems": MOST,
                "items": each,
                "description": "One entry for each.",
            }
        },
        ["heinzels"],
    )


__all__ = ["CREW_SAYS", "MOST", "change_schema", "looking", "make_schema", "properties"]
