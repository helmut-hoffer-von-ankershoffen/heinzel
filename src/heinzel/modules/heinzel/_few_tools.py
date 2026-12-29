"""Few tools for a chat: one verb for what a dozen small ones do (ADR 0220).

Every tool stays where it is built, with its rules, its record and its card. This only puts the ones about the same
thing behind one name, with `do` for which of them is meant, and says the small names in hz's own texts anew. Whether a
model works better with few or with many is tried with the same sentences: `HZ_HEINZEL_TOOLS=few` or `many`; the better
one stays, and then the switch goes. A file of its own, which no published hz has loaded (ADR 0180).
"""

import os
import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, cast

if TYPE_CHECKING:
    from pydantic_ai import Tool

SWITCH: Final = "HZ_HEINZEL_TOOLS"
DO: Final = "do"
_TOGETHER: Final[dict[str, tuple[str, dict[str, str]]]] = {
    "heinzels": ("The Heinzels of your person.", {"list": "heinzel_list", "read": "heinzel_read"}),
    "notes": (
        "Find and read the notes all Heinzels share.",
        {"search": "note_search", "read": "note_read", "tags": "tag_list"},
    ),
    "note_write": (
        "Write in the notes all Heinzels share.",
        {"write": "note_write", "delete": "note_delete", "join_tags": "tag_join", "follow_tag": "tag_follow"},
    ),
    "history": (
        "What was said and done, from hz's own records.",
        {
            "search": "transcript_search",
            "read": "transcript_read",
            "days": "transcript_timeline",
            "deeds": "deeds_list",
            "messages": "message_list",
        },
    ),
    "ask": (
        "What needs a yes of your person, or a press.",
        {
            "access": "access_ask",
            "place": "place_change",
            "day_limit": "day_limit",
            "thinking": "think_change",
            "job_model": "job_model",
        },
    ),
}
"""Each verb: what it is about, and which small tool each `do` is."""


def wanted() -> bool:
    """Whether the trial switch asks for the few."""
    return os.environ.get(SWITCH, "").strip().lower() == "few"


def _inside(names: "Mapping[str, Tool[Any]]") -> dict[str, dict[str, str]]:
    """The small tools of this turn that go behind each verb; one alone keeps its own name."""
    found = {verb: {do: name for do, name in each.items() if name in names} for verb, (_, each) in _TOGETHER.items()}
    return {verb: each for verb, each in found.items() if len(each) > 1}


def said_anew(text: str, names: "Mapping[str, Tool[Any]]") -> str:
    """Hz's own `text` with the small names as the model has to say them now."""
    new = {name: f"{verb} ({DO}: {do})" for verb, each in _inside(names).items() for do, name in each.items()}
    if not new:
        return text
    return re.sub(rf"\b(?:{'|'.join(sorted(new, key=len, reverse=True))})\b", lambda found: new[found[0]], text)


def _properties(tool: "Tool[Any]") -> dict[str, Any]:
    return dict(cast("dict[str, Any]", tool.function_schema.json_schema.get("properties") or {}))


def _takes(each: "Mapping[str, Tool[Any]]") -> dict[str, Any]:
    """The arguments of all of them; one that means something else in each says so."""
    met = dict[str, list[tuple[str, dict[str, Any]]]]()
    for do, tool in each.items():
        for name, schema in _properties(tool).items():
            met.setdefault(name, []).append((do, schema))
    takes = dict[str, Any]()
    for name, ways in met.items():
        bare = [{key: value for key, value in schema.items() if key != "description"} for _, schema in ways]
        said = dict[str, list[str]]()
        for do, schema in ways:
            said.setdefault(str(schema.get("description") or ""), []).append(do)
        everywhere = len(ways) == len(each) and len(said) == 1
        words = [text if everywhere else f"{', '.join(dos)}: {text}".rstrip(": ") for text, dos in said.items()]
        kinds = [*{str(one): one for one in bare}.values()]
        kind = kinds[0] if len(kinds) == 1 else {"anyOf": kinds}
        takes[name] = kind | ({"description": " ".join(words)} if any(words) else {})
    return takes


def _needs(tool: "Tool[Any]") -> str:
    required = [str(name) for name in cast("list[Any]", tool.function_schema.json_schema.get("required") or [])]
    return f" Needs {', '.join(required)}." if required else ""


def as_wanted(tools: "list[Tool[Any]]") -> "tuple[list[Tool[Any]], Callable[[str], str]]":
    """The tools of a turn as the trial switch wants them, and how hz's own texts name them then."""
    if not wanted():
        return tools, lambda text: text
    named = {tool.name: tool for tool in tools}
    return few(tools), lambda text: said_anew(text, named)


def few(tools: "Sequence[Tool[Any]]") -> "list[Tool[Any]]":
    """`tools` with the ones about the same thing behind one verb; every other one stays as it is."""
    from pydantic_ai import Tool  # noqa: PLC0415 - only a turn needs the engine

    named = {tool.name: tool for tool in tools}
    inside = _inside(named)

    def through(verb: str, each: "dict[str, Tool[Any]]") -> Callable[..., object]:
        def called(**arguments: Any) -> object:  # noqa: ANN401 - the model's arguments; the small tool looks at them
            do = str(arguments.pop(DO, ""))
            if do not in each:
                return f"Error: {verb} needs `{DO}`: one of {', '.join(each)}"
            known = _properties(each[do])
            if other := [name for name, value in arguments.items() if value is not None and name not in known]:
                return f"Error: `{DO}: {do}` takes no {', '.join(other)}; it takes {', '.join(known) or 'nothing'}"
            given = {name: value for name, value in arguments.items() if value is not None}
            return cast("Callable[..., object]", each[do].function)(**given)

        return called

    made = list["Tool[Any]"]()
    for verb, dos in inside.items():
        each = {do: named[name] for do, name in dos.items()}
        what = "\n".join(
            f"- {DO}: {do}. {said_anew(tool.description or '', named)}{_needs(tool)}" for do, tool in each.items()
        )
        which: dict[str, Any] = {"type": "string", "enum": [*each], "description": "Which of them you mean."}
        takes = {
            name: schema | {"description": said_anew(str(schema.get("description", "")), named)}
            for name, schema in _takes(each).items()
        }
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {DO: which} | takes,
            "required": [DO],
            "additionalProperties": False,
        }
        # hz's own tools go one after the other, for the second may need what the first has written.
        alone = any(tool.sequential for tool in each.values())
        made.append(
            Tool.from_schema(through(verb, each), verb, f"{_TOGETHER[verb][0]}\n{what}", schema, sequential=alone)
        )
    hidden = {name for each in inside.values() for name in each.values()}
    rest = [tool for tool in tools if tool.name not in hidden]
    for tool in rest:
        if tool.description and not tool.name.startswith("mcp__"):  # what others say of theirs stays as it is
            tool.description = said_anew(tool.description, named)
    return [*rest, *made]


__all__ = ["DO", "SWITCH", "as_wanted", "few", "said_anew", "wanted"]
