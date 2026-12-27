"""One verb for what several small tools do, while the trial runs (ADR 0220). Everything in here is made up."""

from typing import Any

import pytest
from pydantic_ai import Tool

from heinzel.modules.heinzel._few_tools import _TOGETHER, DO, SWITCH, as_wanted, few
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = pytest.mark.unit


def tool(name: str, said: list[Any], takes: dict[str, Any], *needs: str, **more: Any) -> Tool[Any]:
    def called(**arguments: Any) -> str:
        said.append((name, arguments))
        return f"{name} did it"

    schema = {"type": "object", "properties": takes, "required": [*needs], "additionalProperties": False}
    return Tool.from_schema(called, name, f"What {name} does; look with note_search first.", schema, **more)


@pytest.fixture
def said() -> list[Any]:
    return []


@pytest.fixture
def tools(said) -> list[Tool[Any]]:
    text = {"type": "string"}
    return [
        tool("note_search", said, {"words": text, "limit": {"type": "integer"}}, "words", sequential=True),
        tool("note_read", said, {"note": text | {"description": "Its id."}, "limit": text}, "note", sequential=True),
        tool("heinzel_list", said, {"about": text}),
        tool("mcp__hz__calendar_agenda", said, {}),
    ]


def test_the_switch_decides_and_without_it_all_stays(tools, monkeypatch):
    monkeypatch.delenv(SWITCH, raising=False)
    same, anew = as_wanted(tools)
    assert same is tools
    assert anew("Use note_search.") == "Use note_search."
    monkeypatch.setenv(SWITCH, "few")
    fewer, anew = as_wanted(tools)
    assert [each.name for each in fewer] == ["heinzel_list", "mcp__hz__calendar_agenda", "notes"]
    assert anew("Use note_search.") == "Use notes (do: search)."


def test_a_verb_calls_the_small_tool_that_is_meant(tools, said):
    notes = few(tools)[-1]
    schema = notes.function_schema.json_schema
    assert schema["properties"][DO]["enum"] == ["search", "read"]
    assert schema["properties"]["limit"]["anyOf"] == [{"type": "integer"}, {"type": "string"}]
    assert schema["properties"]["note"]["description"] == "read: Its id."
    assert "- do: search. What note_search does" not in notes.description
    assert "Needs words." in notes.description
    assert notes.sequential
    call: Any = notes.function
    assert call(do="search", words="tea", note=None) == "note_search did it"
    assert said == [("note_search", {"words": "tea"})]


def test_what_does_not_fit_is_said_and_nothing_is_called(tools, said):
    call: Any = few(tools)[-1].function
    assert call(words="tea").startswith("Error: notes needs `do`")
    assert call(do="burn").startswith("Error: notes needs `do`")
    assert call(do="read", words="tea").startswith("Error: `do: read` takes no words")
    assert said == []


def test_every_small_name_is_a_tool_of_the_chat_and_none_has_a_do_of_its_own(crew):  # noqa: F811
    schemas = {str(each["name"]): each["schema"] for each in crew.tools().schemas}
    behind = {name for _, each in _TOGETHER.values() for name in each.values()}
    there = behind & set(schemas)
    assert {"heinzel_list", "heinzel_read"} <= there
    assert [name for name in there if DO in schemas[name]["properties"]] == []
