from collections.abc import Callable
from typing import Annotated, ClassVar, Literal

import pytest
from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import SettingsConfigDict

from heinzel import Config, Module, ModuleSettings
from heinzel.modules.system.config import ConfigService
from heinzel.modules.system.config._schema import reference_hints, setting_schemas

pytestmark = pytest.mark.unit


class Room(BaseModel):
    """A meeting room."""

    name: str = Field(description="What it is called.")
    seats: Annotated[int, Field(ge=1, le=40)] = 4


class Floor(BaseModel):
    """A floor of rooms."""

    rooms: list[Room] = Field(default_factory=list, description="Its rooms.")


class Node(BaseModel):
    """A tree."""

    children: list["Node"] = Field(default_factory=list)


class OfficeSettings(ModuleSettings):
    """Settings of the office module."""

    floors: list[Floor] = Field(default=[], description="The floors.")
    lobby: Room = Field(default=Room(name="Lobby"), description="Where guests wait.")
    mood: Literal["calm", "busy"] = Field(default="calm", description="How it feels.")
    tree: Node = Field(default=Node(), description="A recursive model.")


def test_nested_models_are_resolved_inline_with_their_bounds_and_descriptions():
    floors = setting_schemas(OfficeSettings)["floors"]
    room = floors["items"]["properties"]["rooms"]["items"]
    assert floors["description"] == "The floors."
    assert room["properties"]["seats"] == {
        "default": 4,
        "maximum": 40,
        "minimum": 1,
        "title": "Seats",
        "type": "integer",
    }
    assert room["properties"]["name"]["description"] == "What it is called."
    assert "$ref" not in str(floors)


def test_a_referenced_model_keeps_the_fields_own_description_and_default():
    lobby = setting_schemas(OfficeSettings)["lobby"]
    assert (lobby["description"], lobby["default"]) == ("Where guests wait.", {"name": "Lobby", "seats": 4})
    assert lobby["properties"]["name"]["type"] == "string"


def test_enums_are_kept():
    assert setting_schemas(OfficeSettings)["mood"]["enum"] == ["calm", "busy"]


def test_a_recursive_model_is_described_once_without_a_ref():
    tree = setting_schemas(OfficeSettings)["tree"]
    assert tree["properties"]["children"]["items"] == {}
    assert "$ref" not in str(tree)


class OpaqueSettings(ModuleSettings):
    """A setting JSON Schema can't describe."""

    check: Callable[[], int] = Field(default=int, description="A callable.")


class UnserializableDefaultSettings(ModuleSettings):
    """A setting whose default JSON can't hold."""

    kind: type[int] = Field(default=int, description="A class.")


def test_a_default_json_cannot_hold_is_left_out_of_the_schema():
    assert "default" not in setting_schemas(UnserializableDefaultSettings)["kind"]


def test_a_model_without_a_json_schema_gives_no_schemas():
    assert setting_schemas(OpaqueSettings) == {}


def test_every_setting_reports_its_schema(make_kernel):
    module = Module("office", "x")
    module.settings(OfficeSettings)
    kernel = make_kernel(office=module, config=Config(files=(), data={}))
    assert ConfigService(kernel).get("office.mood").json_schema == {
        "default": "calm",
        "description": "How it feels.",
        "enum": ["calm", "busy"],
        "title": "Mood",
        "type": "string",
    }
    assert ConfigService(kernel).get("hz.log_level").json_schema is not None


class VaultSettings(ModuleSettings):
    """A setting also read from another variable, under an alias."""

    model_config = SettingsConfigDict(populate_by_name=True)
    section_title: ClassVar[str | None] = "The vault"

    token: SecretStr | None = Field(default=None, validation_alias=AliasChoices("VAULT_TOKEN", "VAULT_PASSWORD"))


def test_a_setting_with_an_alias_has_its_schema_under_its_name_and_a_secret_is_write_only():
    token = setting_schemas(VaultSettings)["token"]
    assert {"format": "password", "type": "string", "writeOnly": True} in token["anyOf"]


def test_a_settings_title_names_its_section(make_kernel):
    module = Module("vault", "A vault.")
    module.settings(VaultSettings)
    kernel = make_kernel(vault=module, config=Config(files=(), data={}))
    assert ConfigService(kernel).get("vault.token").section_title == "The vault"
    assert ConfigService(kernel).get("hz.log_level").section_title == "General"


def test_a_file_and_the_docs_say_the_choices_and_an_example_settings_shows_as_controls():
    schema = {"anyOf": [{"enum": ["a", "b"], "type": "string"}, {"type": "null"}], "examples": [["x", "{y}"]]}
    assert reference_hints(schema) == ' Choices: a, b. Example: ["x", "{y}"].'
    assert reference_hints({"type": "string"}) == ""
    assert reference_hints(None) == ""


def test_a_schema_is_generated_once_and_what_a_caller_writes_into_it_stays_with_the_caller(monkeypatch):
    class CountedSettings(ModuleSettings):
        """Settings whose schema generation is counted."""

        lobby: Room = Field(default=Room(name="Lobby"), description="Where guests wait.")

    generated = []
    generate = CountedSettings.model_json_schema
    monkeypatch.setattr(
        CountedSettings, "model_json_schema", lambda **kwargs: generated.append(1) or generate(**kwargs)
    )
    first = setting_schemas(CountedSettings)
    expected = repr(first)
    first["lobby"]["x-options"] = {"source": "values"}
    first["lobby"]["default"]["name"] = "Changed"
    first["lobby"]["properties"]["seats"]["maximum"] = 1
    first["lobby"]["required"].append("changed")
    assert repr(setting_schemas(CountedSettings)) == expected
    assert generated == [1]
