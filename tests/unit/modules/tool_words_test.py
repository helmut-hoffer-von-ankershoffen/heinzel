"""A tool in the fewest words a model needs."""

import pytest
from pydantic import BaseModel, Field

from heinzel.modules.heinzel._tool_words import ToolWords, details_tool, meant, spoken, tool_lines

pytestmark = pytest.mark.unit


class _Look(BaseModel):
    hat: str
    size: int | None = None


class _Wish(BaseModel):
    name: str = Field(description="What it\n is called.")
    minutes: int = Field(60, ge=5, le=1440)
    days: list[_Look] = []
    look: _Look | None = None
    more: dict[str, int] = {}


def _tool(name="mcp__hz__wish", model=_Wish):
    return ToolWords(name, "Make a\n  wish.", model.model_json_schema())


def test_a_tool_is_one_line_with_the_kind_of_each_argument():
    look = "{hat: string, size?: integer}"
    fields = f"name: string, minutes?: integer 5-1440, days?: {look}[], look?: {look}, more?: {{[name]: integer}}"
    assert _tool().line == f"- mcp__hz__wish({fields}): Make a wish."


@pytest.mark.parametrize(
    ("schema", "kind"),
    [
        ({"enum": ["a", "ü"]}, '"a"|"ü"'),
        ({"const": "a"}, '"a"'),
        ({"type": ["string", "null"]}, "string"),
        ({"type": "array", "items": {"enum": [1, 2]}}, "(1|2)[]"),
        ({"type": "integer", "minimum": 0}, "integer"),
        ({"anyOf": [{"type": "null"}]}, "any"),
        ({"type": "object"}, "object"),
        ({}, "any"),
        ({"$ref": "#/$defs/Gone"}, "any"),
    ],
)
def test_each_way_a_schema_says_a_kind(schema, kind):
    assert ToolWords("t", "", {"properties": {"x": schema}, "required": ["x"]}).line == f"- t(x: {kind})"


def test_a_kind_that_holds_itself_ends():
    knot = {"type": "object", "properties": {"next": {"$ref": "#/$defs/Knot"}}}
    line = ToolWords("t", "", {"properties": {"x": {"$ref": "#/$defs/Knot"}}, "$defs": {"Knot": knot}}).line
    assert line.count("next") < 5


def test_only_tools_of_hz_are_brief_and_tell_the_rest_when_asked():
    """What the turn's own tools say about an argument decides what the model does, so it always stands there."""
    brief, own = _tool(), _tool("job_change")
    assert "What it is called." not in tool_lines([brief])
    assert "    name: What it is called." in tool_lines([own])
    [details] = details_tool([brief, own])
    assert details.name == "tool_details"
    assert details.function("mcp__hz__wish") == brief.whole
    assert "no more" in details.function("job_change")


def test_there_is_nothing_to_ask_when_every_line_says_it_all():
    assert details_tool([_tool("job_change"), _tool("mcp__hz__look", _Look)]) == []


@pytest.mark.parametrize(
    ("full", "short"),
    [
        ("mcp__hz__org_calendar", "hz.org_calendar"),
        ("mcp__work_mail-2__list_all", "work_mail-2.list_all"),
        ("job_change", "job_change"),
    ],
)
def test_a_name_that_looks_like_a_tool_of_an_agent_cli_has_a_short_form_and_comes_back(full, short):
    assert spoken(f"Use {full}, or {full}.") == f"Use {short}, or {short}."
    assert meant(short) == full


def test_the_short_form_also_names_all_tools_of_a_server():
    assert spoken("Your tools named mcp__hz__* are hz's own.") == "Your tools named hz.* are hz's own."
    assert meant("../hz.md") == "../hz.md"
