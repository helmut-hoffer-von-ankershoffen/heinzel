"""`hz system config show` says where each value comes from and what its default is (the web app's Settings screen)."""

import tomllib
from typing import ClassVar

import pytest
from pydantic import Field, SecretStr, model_validator
from pydantic_core import PydanticSerializationError

from heinzel import Config, Module, ModuleSettings
from heinzel.kernel import ConfigFile, user_config_dir
from heinzel.modules.system.config import ConfigService

pytestmark = pytest.mark.unit


class ExampleSettings(ModuleSettings):
    """Settings of the example module."""

    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"greeting", "loud", "retries"})
    greeting: str = "Hello"
    nickname: str | None = None
    zones: list[str] = Field(default_factory=lambda: ["Europe/Berlin", "Asia/Tokyo"])
    loud: bool = False
    retries: int = 3


class GuardedSettings(ModuleSettings):
    """Settings a project file may not set."""

    command: str = "safe"
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"command"})


def layered(tmp_path, section: str, user: dict[str, object], project: dict[str, object]) -> Config:
    files = (ConfigFile("user", tmp_path / "user.toml"), ConfigFile("project", tmp_path / "hz.toml"))
    return Config(
        files=files,
        data={section: user | project},
        layers=tuple(zip(files, ({section: user}, {section: project}), strict=True)),
    )


def test_each_value_names_the_layer_it_comes_from_and_its_default(make_kernel, monkeypatch, tmp_path):
    module = Module("example", "x")
    module.settings(ExampleSettings)
    config = layered(tmp_path, "example", {"greeting": "Hi", "loud": True}, {"loud": False})
    monkeypatch.setenv("HZ_EXAMPLE__RETRIES", "5")
    settings = {
        s.key: s
        for s in ConfigService(make_kernel(example=module, config=config)).report().settings
        if s.section == "example"
    }
    assert (settings["greeting"].source, settings["greeting"].default) == ("user", "Hello")
    assert settings["loud"].source == "project"  # the last file that sets it wins
    assert (settings["retries"].source, settings["retries"].value) == ("env", 5)
    assert (settings["nickname"].source, settings["nickname"].default) == ("default", None)
    assert settings["zones"].default == ["Europe/Berlin", "Asia/Tokyo"]  # a factory's default, computed


def test_a_value_a_project_file_may_not_set_comes_from_the_layer_below(make_kernel, tmp_path):
    module = Module("guarded", "x")
    module.settings(GuardedSettings)
    config = layered(tmp_path, "guarded", {"command": "mine"}, {"command": "theirs"})
    settings = {s.key: s for s in ConfigService(make_kernel(guarded=module, config=config)).report().settings}
    assert (settings["command"].value, settings["command"].source) == ("mine", "user")


@pytest.mark.parametrize("scope", ["user", "project"])
def test_the_report_reads_the_files_afresh_so_a_change_shows_at_once(make_kernel, tmp_path, monkeypatch, scope):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "user"))
    module = Module("example", "x")
    module.settings(ExampleSettings)
    path = tmp_path / ("hz.toml" if scope == "project" else "user/config.toml")
    path.parent.mkdir(exist_ok=True)
    path.write_text('[example]\ngreeting = "Hi"\n', encoding="utf-8")
    service = ConfigService(make_kernel(example=module, config=Config.load(tmp_path)))
    path.write_text('[example]\ngreeting = "Moin"\nretries = "many"\n', encoding="utf-8")
    settings = {s.key: s for s in service.report().settings if s.section == "example"}
    # A value of the person's that the settings refuse keeps what was booted; a project's alone is ignored.
    assert settings["greeting"].value == ("Hi" if scope == "user" else "Moin")
    assert (settings["retries"].value, settings["retries"].source) == (3, "default" if scope == "project" else "user")
    path.write_text('[example]\ngreeting = "Moin"\n', encoding="utf-8")
    settings = {s.key: s for s in service.report().settings if s.section == "example"}
    assert (settings["greeting"].value, settings["greeting"].source) == ("Moin", scope)


def test_a_value_with_no_json_form_is_refused_not_written_as_text(make_kernel, tmp_path):
    module = Module("example", "x")
    module.settings(ExampleSettings)
    service = ConfigService(make_kernel(example=module, config=Config.load(tmp_path)))
    with pytest.raises(PydanticSerializationError):
        service._write("example.greeting", object())
    assert not (tmp_path / "hz.toml").exists()


class KeyedSettings(ModuleSettings):
    """Settings with a secret and a rule across two of them."""

    key: SecretStr = SecretStr("")
    low: int = 1
    high: int = 5

    @model_validator(mode="after")
    def _in_order(self):
        if self.low > self.high:
            msg = "low is above high"
            raise ValueError(msg)
        return self


def report_of(make_kernel, tmp_path, text):
    user = user_config_dir() / "config.toml"
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text(text)
    keyed, example = Module("keyed", "x"), Module("example", "x")
    keyed.settings(KeyedSettings)
    example.settings(ExampleSettings)
    service = ConfigService(make_kernel(keyed=keyed, example=example, config=Config.load(tmp_path)))
    return service, {f"{s.section}.{s.key}": s.value for s in service.report().settings}


def test_a_wrong_value_is_shown_as_written_beside_all_the_others(make_kernel, tmp_path):
    text = '[example]\nretries = "many"\ngreeting = "Hi"\n[keyed]\nlow = 2\n'
    _, shown = report_of(make_kernel, tmp_path, text)
    assert (shown["example.retries"], shown["example.greeting"], shown["keyed.low"]) == ("many", "Hi", 2)


def test_a_wrong_secret_stays_masked(make_kernel, tmp_path):
    _, shown = report_of(make_kernel, tmp_path, "[keyed]\nkey = 12345\nlow = 2\n")
    assert (shown["keyed.key"], shown["keyed.low"]) == ("**********", 2)


def test_values_that_only_together_are_wrong_never_hide_the_other_modules(make_kernel, tmp_path):
    _, shown = report_of(make_kernel, tmp_path, '[keyed]\nlow = 9\n[example]\ngreeting = "Hi"\n')
    assert shown["example.greeting"] == "Hi"


def test_a_wrong_value_is_corrected_while_another_module_has_one_too(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('[example]\nretries = "many"\n[keyed]\nlow = "x"\n')
    keyed, example = Module("keyed", "x"), Module("example", "x")
    keyed.settings(KeyedSettings)
    example.settings(ExampleSettings)
    service = ConfigService(make_kernel(keyed=keyed, example=example, config=Config.load(tmp_path)))
    service.set("example.retries", "4")
    service.unset("keyed.low")
    assert Config.load(tmp_path).section("example") == {"retries": 4}
    assert Config.load(tmp_path).section("keyed") == {}


def test_what_a_project_may_not_set_is_not_shown_as_the_value_beside_a_wrong_one(make_kernel, tmp_path):
    """The project's `low` is ignored: its table has no place among the values in effect."""
    files = (ConfigFile("user", tmp_path / "user.toml"), ConfigFile("project", tmp_path / "hz.toml"))
    files[0].path.write_text('[keyed]\nlow = 2\nhigh = "x"\n')
    files[1].path.write_text("[keyed]\nlow = 4\n")
    keyed = Module("keyed", "x")
    keyed.settings(KeyedSettings)
    layers = tuple((file, tomllib.loads(file.path.read_text())) for file in files)
    config = Config(files=files, data={"keyed": {"low": 4, "high": "x"}}, layers=layers)
    shown = {
        f"{s.section}.{s.key}": s.value
        for s in ConfigService(make_kernel(keyed=keyed, config=config)).report().settings
    }
    assert (shown["keyed.low"], shown["keyed.high"]) == (2, "x")
