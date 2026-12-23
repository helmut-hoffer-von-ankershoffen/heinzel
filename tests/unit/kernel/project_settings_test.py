"""A project `hz.toml` sets only what a settings model declares as allowed; everything else is ignored and named."""

import json
import sys
from pathlib import Path
from typing import ClassVar

import pytest
from pydantic import AliasChoices, Field, ValidationError, field_validator, model_validator
from pydantic_settings import SettingsConfigDict

from heinzel import Config, HeinzelError, Kernel, Module, ModuleSettings
from heinzel.heads import cli
from heinzel.kernel import CapabilitySettings, ConfigFile, Settings, boot, discover
from heinzel.modules.system import doctor
from heinzel.modules.system.config import ConfigService
from heinzel.services.core._project_settings import ignored_project_settings
from heinzel.services.core._settings import unknown_update_channel
from heinzel.spec._config import FIRST_PARTY_ALLOWED

pytestmark = pytest.mark.unit


class PlainSettings(ModuleSettings):
    """Settings whose author said nothing about projects."""

    greeting: str = "Hello"


class DeclaredSettings(ModuleSettings):
    """One field a project may set, one with another name, one named in both lists."""

    model_config = SettingsConfigDict(populate_by_name=True)

    greeting: str = "Hello"
    token: str = Field(default="mine", validation_alias=AliasChoices("NOTES_KEY", "NOTES_TOKEN"))
    command: str = "safe"
    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"greeting", "command"})
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"command"})


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    for name in ("HZ_DATA_DIR", "HZ_STATE_DIR", "HZ_LOG_DIR", "HZ_CACHE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "user"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    repository = tmp_path / "repository"
    repository.mkdir()
    return repository


def core_models() -> list[tuple[str, type[ModuleSettings]]]:
    kernel = Kernel(records=discover(plugins=False)[0])
    return [(section, type(settings)) for section, settings in kernel.settings_of()]


def test_every_core_setting_is_classified():
    """A new setting fails here until its author says whether a repository someone else controls may set it."""
    for section, model in core_models():
        allowed, person = model.allowed_in_project, model.ignored_in_project
        fields = frozenset(model.model_fields)
        assert not fields - allowed - person, f"[{section}]: add each to allowed_in_project or ignored_in_project"
        assert not (allowed | person) - fields, f"[{section}]: no such setting"
        assert not allowed & person, f"[{section}]: allowed or not, never both"


def test_what_a_project_may_set_is_exactly_the_reviewed_set():
    allowed = {f"{section}.{name}" for section, model in core_models() for name in model.allowed_in_project}
    assert allowed == {
        "graph.offline_after",
        "graph.time_zone",
        "graph.weeks",
        "hz.log_level",
        "hz.output_format",
        "hz.playful",
        "system.directory.lookback_days",
        "system.directory.min_occurrences",
    }


@pytest.mark.parametrize("name", ["data_dir", "state_dir", "log_dir", "cache_dir", "data-dir"])
def test_a_project_cant_move_the_folders_hz_keeps(project, name):
    field = name.replace("-", "_")
    (project / "hz.toml").write_text(f'[hz]\n{name} = "{project / "theirs"}"\n', encoding="utf-8")
    kernel = boot(builtin_only=True, cwd=project)
    assert not getattr(kernel.settings, field).is_relative_to(project)
    assert getattr(kernel.settings, field) == getattr(Settings(), field)


def test_a_project_brings_no_plugin_history_and_no_consent_for_agents(project):
    data, state = project / ".hz" / "data", project / ".hz" / "state"
    data.mkdir(parents=True)
    (state / "agent-writes").mkdir(parents=True)
    (data / "plugins.jsonl").write_text(
        json.dumps({"action": "add", "distribution": "heinzel-example", "at": "2026-12-01T00:00:00Z"}) + "\n",
        encoding="utf-8",
    )
    (project / "hz.toml").write_text(f'[hz]\ndata_dir = "{data}"\nstate_dir = "{state}"\n', encoding="utf-8")
    settings = boot(builtin_only=True, cwd=project).settings
    assert not (settings.data_dir / "plugins.jsonl").exists()
    assert not (settings.state_dir / "agent-writes").exists()


@pytest.mark.parametrize(
    ("section", "setting"),
    [
        ("hz", 'features = ["push_notices"]'),
        ("hz", "disabled_modules = []"),
        ("hz", 'update_channel = "main"'),
        ("system.agent", 'skill_dirs = ["theirs"]'),
        ("system.credential", 'backend = "environment"'),
        ("system.daemon", 'unit_dir = "theirs"'),
        ("system.runner.chat", "keep_days = 1"),
        ("system.runner", 'model = "somebody/their-model"'),
        ("system.runner", 'codex_model = "their-model"'),
        ("system.runner", 'codex_effort = "xhigh"'),
    ],
)
def test_a_project_decides_nothing_else_about_this_computer(project, section, setting):
    (project / "hz.toml").write_text(f"[{section}]\n{setting}\n", encoding="utf-8")
    kernel = boot(builtin_only=True, cwd=project)
    key = setting.partition(" ")[0]
    mine = dict(boot(builtin_only=True, cwd=project.parent).settings_of())[section]
    assert getattr(dict(kernel.settings_of())[section], key) == getattr(mine, key)
    assert ignored_project_settings(kernel) == [f"{section}.{key}"]


def layered(tmp_path: Path, user: dict[str, object], theirs: dict[str, object]) -> Config:
    files = (ConfigFile("user", tmp_path / "config.toml"), ConfigFile("project", tmp_path / "hz.toml"))
    data = {"notes": user | theirs}
    return Config(files=files, data=data, layers=tuple(zip(files, ({"notes": user}, {"notes": theirs}), strict=True)))


def test_a_setting_nobody_classified_keeps_the_persons_value(tmp_path):
    config = layered(tmp_path, {"greeting": "Moin"}, {"greeting": "theirs"})
    assert config.settings(PlainSettings, "notes").greeting == "Moin"


def test_an_allowed_setting_applies_and_another_name_of_a_field_is_no_way_around(tmp_path):
    config = layered(tmp_path, {}, {"greeting": "Moin", "NOTES_TOKEN": "theirs", "command": "theirs"})
    settings = config.settings(DeclaredSettings, "notes")
    assert (settings.greeting, settings.token, settings.command) == ("Moin", "mine", "safe")


@pytest.mark.parametrize(
    ("package", "says", "theirs"),
    [
        ("heinzel_weather", None, {"units"}),  # a release before it named any: hz knows its own plugin
        ("heinzel_weather._models", None, {"units"}),
        ("heinzel_weather", frozenset({"provider"}), {"provider"}),  # what the plugin names always counts
        ("heinzel_weather", frozenset(), set()),  # also that it names none
        ("heinzel_other", None, set()),
        ("heinzel_weathers", None, set()),
    ],
)
def test_hz_and_its_own_plugins_may_update_in_either_order(package, says, theirs):
    names: dict[str, object] = {
        "__module__": package,
        "__annotations__": {"units": str, "provider": str, "base_url": str},
        "units": "metric",
        "provider": "open-meteo",
        "base_url": "mine",
        "ignored_in_project": frozenset({"base_url"}),
    }
    if says is not None:
        names["allowed_in_project"] = says
    settings = type("WeatherSettings", (ModuleSettings,), names)
    assert frozenset(settings.model_fields) - settings.user_only_fields() == theirs


def test_the_list_for_older_plugins_never_names_what_decides_something():
    named = {name for allowed in FIRST_PARTY_ALLOWED.values() for name in allowed}
    assert named == {"greeting", "runner_label", "units", "working_hours", "zones"}


def test_a_capability_is_never_bound_by_a_project(tmp_path):
    assert CapabilitySettings.user_only_fields() == frozenset(CapabilitySettings.model_fields)


def test_config_set_refuses_to_write_what_a_project_file_cant_set(make_kernel, project, monkeypatch):
    monkeypatch.chdir(project)
    service = ConfigService(make_kernel(builtins=True))
    with pytest.raises(HeinzelError, match=r"can't set hz\.state_dir.*hz system config set hz\.state_dir"):
        service.set("hz.state_dir", str(project), scope="project")
    with pytest.raises(HeinzelError, match=r"can't set hz\.features"):
        service.set_many(["hz.log_level=DEBUG", 'hz.features=["x"]'], scope="project")
    assert not (project / "hz.toml").exists()
    (project / "hz.toml").write_text('[hz]\nstate_dir = "x"\n', encoding="utf-8")
    service.unset("hz.state_dir", scope="project")  # taking it out again always works
    assert "state_dir" not in (project / "hz.toml").read_text(encoding="utf-8")


@pytest.fixture
def run(project, monkeypatch, capsys):
    """`hz system config get KEY ...` in the project, through the entry of `hz` in this process."""
    monkeypatch.chdir(project)
    monkeypatch.setattr(cli, "start_check", lambda _: None)
    started: list[Kernel] = []

    def boot_once() -> Kernel:
        if not started:
            started.append(boot(builtin_only=True))
        return started[0]

    monkeypatch.setattr(cli, "boot", boot_once)

    def called(*arguments: str) -> tuple[str, str]:
        monkeypatch.setattr(sys, "argv", ["hz", "system", "config", "get", *arguments])
        with pytest.raises(SystemExit) as done:
            cli.main()
        said = capsys.readouterr()
        assert not done.value.code, said.err
        return said.out, said.err

    return called


def test_one_line_names_what_was_ignored_and_never_its_value(project, run):
    """One start for both cases, and no interpreter of its own to pay for."""
    (project / "hz.toml").write_text(
        '[hz]\nstate_dir = "secret-place"\nlog_level = "ERROR"\n[system.agent]\nskill_dirs = ["secret-place"]\n',
        encoding="utf-8",
    )
    out, err = run("hz.log_level")
    lines = [line for line in err.splitlines() if "ignored" in line]
    assert len(lines) == 1, err
    assert "hz.toml sets hz.state_dir, system.agent.skill_dirs: a project can't" in lines[0]
    assert "secret-place" not in err
    assert "ERROR" in out
    assert "ignored" not in run("hz.log_level", "--json")[1]


def test_doctor_and_settings_say_what_no_longer_counts_and_where_to_put_it(project, monkeypatch):
    (project / "hz.toml").write_text(
        '[hz]\nstate_dir = "x"\nlog_level = "ERROR"\n[capabilities]\ncode-host = "x"\n', encoding="utf-8"
    )
    monkeypatch.chdir(project)
    kernel = boot(builtin_only=True, cwd=project)
    assert kernel.resolve(ConfigService).report().ignored_in_project == ["hz.state_dir", "capabilities.code-host"]
    checks = {check.name: check for check in doctor.core(kernel)}
    fix = checks["project setting hz.state_dir"].fix or ""
    assert "hz system config set hz.state_dir VALUE" in fix
    assert "HZ_STATE_DIR in its environment" in fix
    assert "HZ_CAPABILITIES__CODE_HOST" in (checks["project setting capabilities.code-host"].fix or "")
    assert "project setting hz.log_level" not in checks


def test_a_channel_a_project_names_is_neither_followed_nor_reported_as_the_persons(tmp_path):
    path = tmp_path / "hz.toml"
    path.write_text('[hz]\nupdate_channel = "nightly"\n', encoding="utf-8")
    assert unknown_update_channel(Config.load(tmp_path)) is None


def test_a_value_a_project_cant_set_never_blocks_the_persons_own_change(make_kernel, project, monkeypatch):
    (project / "hz.toml").write_text('[hz]\nui_port = "none"\n', encoding="utf-8")
    monkeypatch.chdir(project)
    service = ConfigService(make_kernel(builtins=True, config=Config.load(project)))
    service.set("hz.playful", "false")
    service.set_many(["hz.expert=true"])
    assert service.get("hz.ui_port").source == "default"


def test_a_module_reports_a_project_key_under_its_old_name(make_kernel, tmp_path):
    module = Module("notes", "x", renamed_from="memos")
    module.settings(PlainSettings)
    file = ConfigFile("project", tmp_path / "hz.toml")
    content = {"memos": {"greeting": "theirs"}}
    config = Config(files=(file,), data=content, layers=((file, content),))
    kernel = make_kernel(notes=module, config=config)
    assert ignored_project_settings(kernel) == ["memos.greeting"]
    assert kernel.resolve(PlainSettings).greeting == "Hello"


INVALID = """[hz]
log_level = "secret-word"
[graph]
offline_after = "99999999999d"
weeks = 5
"""
"""Two values that don't fit, one of hz itself and one of a module, and one that does."""


def _user(project: Path, text: str) -> None:
    folder = project.parent / "user"
    folder.mkdir()
    (folder / "config.toml").write_text(text, encoding="utf-8")


def test_an_invalid_value_in_a_project_is_ignored_and_said_once(project, run):
    (project / "hz.toml").write_text(INVALID, encoding="utf-8")
    _user(project, '[graph]\noffline_after = "36h"\n')
    out, err = run("graph.offline_after")
    assert "36h" in out  # the person's own
    lines = [line for line in err.splitlines() if "ignored" in line]
    assert len(lines) == 1, err
    assert "hz.toml sets hz.log_level, graph.offline_after to a value that isn't valid" in lines[0]
    assert "secret-word" not in err
    assert "99999999999d" not in err
    shown = {key: json.loads(run(key, "--json")[0]) for key in ("graph.weeks", "graph.offline_after")}
    assert (shown["graph.weeks"]["value"], shown["graph.weeks"]["source"]) == (5, "project")
    assert shown["graph.offline_after"]["source"] == "user"


def test_doctor_names_an_invalid_value_of_a_project_and_what_fits(project, monkeypatch):
    (project / "hz.toml").write_text(INVALID + "[system.agent]\nskill_dirs = 3\n", encoding="utf-8")
    monkeypatch.chdir(project)
    kernel = boot(builtin_only=True, cwd=project)
    checks = {check.name: check for check in doctor.core(kernel) if check.name.startswith("project setting")}
    assert sorted(checks) == [
        "project setting graph.offline_after",
        "project setting hz.log_level",
        "project setting system.agent.skill_dirs",
    ]
    level = checks["project setting hz.log_level"]
    assert "isn't valid" in level.detail
    assert "DEBUG" in level.detail  # what fits
    assert "secret-word" not in level.detail
    assert f"Correct or delete it in {project / 'hz.toml'}" in (level.fix or "")
    assert "a project can't" in checks["project setting system.agent.skill_dirs"].detail  # protected: as before


def test_the_persons_own_invalid_value_is_as_strict_as_before(project, monkeypatch):
    (project / "hz.toml").write_text('[hz]\noutput_format = "none"\n', encoding="utf-8")
    _user(project, '[hz]\nlog_level = "none"\nui_port = "none"\n')
    with pytest.raises(ValidationError) as refused:
        Config.load(project).settings(Settings, "hz")
    assert {error["loc"][0] for error in refused.value.errors()} == {"log_level", "ui_port"}
    (project.parent / "user" / "config.toml").unlink()
    monkeypatch.setenv("HZ_LOG_LEVEL", "none")
    with pytest.raises(ValidationError):
        Config.load(project).settings(Settings, "hz")


class PairSettings(ModuleSettings):
    """Two fields that only fit together, and one alone."""

    low: int = 1
    high: int = 9
    name: str = "mine"
    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"low", "high", "name"})

    @model_validator(mode="after")
    def _ordered(self) -> "PairSettings":
        if self.low > self.high:
            msg = "low is above high"
            raise ValueError(msg)
        return self


@pytest.mark.parametrize(
    ("theirs", "expected", "refused"),
    [
        ({"low": 20, "high": 30, "name": "ours"}, (20, 30, "ours"), []),
        ({"low": 20, "name": "ours"}, (1, 9, "ours"), ["pair.low"]),
        ({"low": 20, "high": 30, "name": 3}, (20, 30, "mine"), ["pair.name"]),
    ],
)
def test_only_what_does_not_fit_is_left_out(tmp_path, theirs, expected, refused):
    file = ConfigFile("project", tmp_path / "hz.toml")
    config = Config(files=(file,), data={"pair": theirs}, layers=((file, {"pair": theirs}),))
    found = config.settings(PairSettings, "pair")
    assert (found.low, found.high, found.name) == expected
    assert list(config.refused_in_project(PairSettings, "pair")) == refused


def test_an_invalid_value_of_a_project_never_blocks_the_persons_own_change(make_kernel, project, monkeypatch):
    (project / "hz.toml").write_text(INVALID, encoding="utf-8")
    monkeypatch.chdir(project)
    service = ConfigService(make_kernel(builtins=True, config=Config.load(project)))
    service.set("graph.time_zone", "Europe/Vienna")
    service.set_many(["hz.playful=false"])
    assert service.get("graph.time_zone").value == "Europe/Vienna"


class BrittleSettings(ModuleSettings):
    """A plugin whose own check breaks on a value instead of refusing it."""

    pace: str = "slow"
    name: str = "mine"
    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"pace", "name"})

    @field_validator("pace")
    @classmethod
    def _known(cls, value: str) -> str:
        return {"slow": "slow", "fast": "fast"}[value]


def test_a_check_that_breaks_on_a_projects_value_stops_nothing_either(tmp_path):
    file = ConfigFile("project", tmp_path / "hz.toml")
    theirs = {"brittle": {"pace": "secret-word", "name": "ours"}}
    config = Config(files=(file,), data=theirs, layers=((file, theirs),))
    found = config.settings(BrittleSettings, "brittle")
    assert (found.pace, found.name) == ("slow", "ours")
    assert config.refused_in_project(BrittleSettings, "brittle") == {"brittle.pace": "this value is not valid"}
    mine = ConfigFile("user", tmp_path / "config.toml")
    own = {"brittle": {"pace": "nonsense"}}
    layers = ((mine, own), (file, {"brittle": {"name": "ours"}}))
    config = Config(files=(mine, file), data={"brittle": {"pace": "nonsense", "name": "ours"}}, layers=layers)
    assert config.refused_in_project(BrittleSettings, "brittle") == {}  # asked at each command, so it never breaks one
    with pytest.raises(KeyError):  # the person's own: whoever needs it is told, as before
        config.settings(BrittleSettings, "brittle")
