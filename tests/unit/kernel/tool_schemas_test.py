"""The schema of a tool's arguments is built once, and is always what building it anew would give."""

import inspect
from types import SimpleNamespace
from typing import Annotated

import pytest
from pydantic import Field

from heinzel import Config, Kernel, Settings
from heinzel.kernel import discover
from heinzel.kernel._exposure import Exposed, exposed, input_schema
from heinzel.services.session._tool_schemas import schema_of
from heinzel.testing import ISOLATED

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def built_ins():
    with pytest.MonkeyPatch.context() as env:
        for name in ISOLATED:
            env.delenv(name, raising=False)
        config = Config.empty()
        return Kernel(config.settings(Settings, "hz"), discover(plugins=False)[0], config=config)


@pytest.mark.parametrize("part", range(4))
def test_every_tool_of_hz_has_the_schema_that_is_built_for_it(built_ins, part):
    tools = exposed(built_ins, "mcp")[part::4]
    assert len(tools) > 20
    for item in tools:
        for _ in range(2):
            assert schema_of(item, input_schema) == input_schema(item), item.name


def _item(func, name="greet", **changed):
    """The operation as a kernel would expose it, with some of its parameters' defaults or annotations changed."""
    parameters = tuple(
        parameter.replace(**changed.get(parameter.name, {}))
        for parameter in inspect.signature(func).parameters.values()
    )
    return Exposed(SimpleNamespace(), SimpleNamespace(func=func), (name,), parameters, str)


@pytest.fixture
def build():
    """Builds as hz does, and keeps the names it was asked for."""

    def built(item):
        built.asked.append(item.name)
        return input_schema(item)

    built.asked = []
    return built


def test_it_is_built_once_and_each_caller_has_their_own(build):
    def greet(name: Annotated[str, Field(description="Whom.")], loud: bool = False) -> str:
        return name.upper() if loud else name

    wanted = input_schema(_item(greet))
    for _ in range(3):
        schema = schema_of(_item(greet), build)
        assert schema == wanted
        schema["properties"]["name"]["description"] = "mine"
        schema["properties"].pop("loud")
    assert build.asked == ["greet"]


@pytest.mark.parametrize(
    "other",
    [{"name": "hail"}, {"loud": {"default": True}}, {"loud": {"annotation": int}}],
    ids=["name", "default", "annotation"],
)
def test_another_name_or_parameter_is_built_anew(build, other):
    def greet(loud: bool = False) -> str:
        return str(loud)

    schema_of(_item(greet), build)
    assert schema_of(_item(greet, **other), build) == input_schema(_item(greet, **other))
    assert len(build.asked) == 2


def test_another_builder_or_a_callable_without_a_place_to_keep_it_is_asked_each_time(build):
    class Greets:
        def __call__(self, loud: bool = False) -> str:
            return str(loud)

    for _ in range(2):
        schema_of(_item(Greets()), build)
    assert len(build.asked) == 2

    def greet(loud: bool = False) -> str:
        return str(loud)

    schema_of(_item(greet), build)
    assert schema_of(_item(greet), lambda _item: {"type": "object"}) == {"type": "object"}
