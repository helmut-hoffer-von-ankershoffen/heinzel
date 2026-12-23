"""What a person reads about an invalid setting: which, where it is set and what to do, never its value."""

import itertools
import traceback

import pytest
from pydantic import BaseModel, ValidationError, field_validator, model_validator
from pydantic_settings import SettingsError

from heinzel import HeinzelError, ModuleSettings
from heinzel.kernel import Config, Settings, user_config_dir
from heinzel.modules.team._models import TeamSettings
from heinzel.services.core import _config_problem
from heinzel.services.core._config import env_prefix
from heinzel.services.core._config_problem import (
    NO_START,
    at_start,
    of_setting,
    tables_of,
    without_values,
)
from heinzel.services.core._refused_value import PLAIN, REFUSED, without_value

pytestmark = pytest.mark.unit

SECRET = "not-a-level-but-a-secret"


def problem_of(model, **values):
    with pytest.raises(ValidationError) as caught:
        model(**values)
    return caught.value


@pytest.fixture
def file():
    path = user_config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_a_wrong_value_in_a_file_names_the_file_and_the_line_to_correct(file):
    file.write_text(f'[hz]\nlog-level = "{SECRET}"\n')
    wrong, then = at_start(problem_of(Settings, log_level=SECRET), {})
    assert wrong.startswith("hz.log_level: Input should be 'DEBUG'")
    assert then == f"Correct or delete log-level under [hz] in {file}. {NO_START}"
    assert SECRET not in wrong + then


def test_a_variable_wins_over_the_files_and_is_unset(file):
    file.write_text(f'[hz]\nlog_level = "{SECRET}"\n')
    _, then = at_start(problem_of(Settings, log_level=SECRET), {"hz_log_level": SECRET})
    assert "run `unset HZ_LOG_LEVEL`" in then


def test_a_problem_nobody_can_place_names_the_files_and_no_variable_of_another_setting(file):
    file.write_text("[hz]\n")
    _, then = at_start(problem_of(Settings, log_level=SECRET), {"HZ_UI_PORT": "1", "PATH": "/bin"})
    assert then == f"Look in: {file}. {NO_START}"


def test_a_file_that_is_damaged_never_hides_the_problem(file):
    file.write_text("[hz")
    wrong, then = at_start(problem_of(Settings, log_level=SECRET), {"HZ_UI_PORT": "1"})
    assert wrong.startswith("hz.log_level: Input should be ")
    assert then == NO_START
    with pytest.raises(HeinzelError, match="is not valid TOML") as caught:
        Config.load()
    assert at_start(caught.value, {}) == (str(caught.value), NO_START)


class NotesSettings(ModuleSettings):
    limit: int = 3


class PairSettings(ModuleSettings):
    low: int = 1
    high: int = 5
    names: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _in_order(self):
        if self.low > self.high:
            msg = f"{self.low} is above {self.high}"
            raise ValueError(msg)
        return self


class Other(BaseModel):
    limit: int = 3


def test_only_a_problem_with_a_known_setting_is_explained(file):
    file.write_text('[notes]\nlimit = "x"\n')
    tables = [(NotesSettings, "notes")]
    assert of_setting(problem_of(NotesSettings, limit=SECRET), tables, {}) == (
        "notes.limit: Input should be a valid integer, unable to parse string as an integer",
        f"Correct or delete limit under [notes] in {file}.",
    )
    assert of_setting(problem_of(Other, limit=SECRET), tables, {}) is None
    assert of_setting(ValueError("x"), tables, {}) is None
    assert _config_problem.at_start(problem_of(Other, limit=SECRET), {})[0].startswith("Other: limit: Input should")


MARK = "ghp_marker0123"


WRONG = (f"http://me:{MARK}@x", [MARK], {MARK: MARK}, {"a": [MARK]}, [[MARK]], f"{MARK} {MARK}")
"""Values of every shape, each with the mark somewhere inside."""


def refusal_of(model, name, value):
    try:
        model.__pydantic_validator__.validate_python({name: value})
    except ValidationError as problem:
        return problem
    return None


def test_no_wrong_value_of_any_setting_is_ever_shown(make_kernel):
    """Many checks of hz's own quote the value; a person may paste what they read into an issue."""
    tried, own = 0, set()
    for model, section in tables_of(make_kernel(builtins=True)):
        for name, value in itertools.product(model.model_fields, WRONG):
            if (problem := refusal_of(model, name, value)) is None:
                continue
            tried += 1
            own |= {f"{section}.{name}" for error in problem.errors() if error["type"] not in PLAIN}
            wrong, then = of_setting(problem, [(model, section)], {})
            assert MARK not in wrong + then + without_values(problem), f"{section}.{name}"
            assert f"{section}.{name}: " in wrong
    assert tried > 300
    assert {"org.email", "org.handle", "org.timezone", "team.repository", "system.state.personal"} <= own


def reading_of(model, section, table):
    """How the reader of settings refuses a table of `section`; None when it takes it."""
    for part in reversed(section.split(".")):
        table = {part: table}
    try:
        Config(files=(), data=table).settings(model, section)
    except ValidationError as refused:
        return refused
    return None


def test_no_wrong_value_is_shown_by_the_reader_of_settings_either(make_kernel):
    """The reader keeps the words of a check that say the same for any value: never those that quote one."""
    kept = set()
    for model, section in tables_of(make_kernel(builtins=True)):
        for name, value in itertools.product(model.model_fields, WRONG):
            if (refused := reading_of(model, section, {name: value})) is None:
                continue
            assert MARK not in str(refused) + repr(refused.errors()), f"{section}.{name}"
            kept |= {error["msg"] for error in refused.errors() if error["type"] == REFUSED}
    assert "A team short name is 1 to 16 printable characters, e.g. DS." in kept  # the same for any value


class RenamedSettings(ModuleSettings):
    host: str = "x"
    tokens: dict[str, str] = {}  # noqa: RUF012 - pydantic copies it
    limit: int = 1

    @model_validator(mode="before")
    @classmethod
    def _renamed(cls, data):
        if "api_url" in data:
            msg = "api_url was replaced by host: remove api_url and set renamed.host, e.g. ghe.example.com"
            raise ValueError(msg)
        return data

    @field_validator("tokens")
    @classmethod
    def _listed(cls, tokens):
        if any(len(key) > 3 for key in tokens):
            msg = f"the name {next(iter(tokens))} is too long"
            raise ValueError(msg)
        return tokens

    @field_validator("limit")
    @classmethod
    def _fits(cls, limit, info):
        if limit > 5:
            msg = f"the host {info.data['host'][:6]} allows 5"
            raise ValueError(msg)
        return limit


def test_a_checks_own_words_are_told_when_they_hold_no_value(monkeypatch):
    """GitHub's plugin says which setting replaced the old one; a value that is its own example hides nothing."""
    config = Config(files=(), data={"renamed": {"api_url": "https://ghe.example.com/api/v3"}})
    with pytest.raises(ValidationError) as refused:
        config.settings(RenamedSettings, "renamed")
    wrong, _ = of_setting(refused.value, [(RenamedSettings, "renamed")], {})
    assert wrong.startswith("renamed: api_url was replaced by host: remove api_url and set renamed.host")


@pytest.mark.parametrize("table", [{"tokens": {MARK: "x"}}, {"host": MARK, "limit": 9}], ids=["a key", "a neighbour"])
def test_words_that_quote_a_key_or_a_part_of_another_setting_are_not_told(table):
    with pytest.raises(ValidationError) as refused:
        Config(files=(), data={"renamed": table}).settings(RenamedSettings, "renamed")
    assert MARK[:6] not in str(refused.value)
    assert "this value is not valid" in str(refused.value)


def test_a_variable_is_replaced_like_a_value_of_a_file(monkeypatch):
    monkeypatch.setenv(f"{env_prefix('renamed')}HOST", MARK)
    with pytest.raises(ValidationError) as refused:
        Config(files=(), data={"renamed": {"limit": 9}}).settings(RenamedSettings, "renamed")
    assert MARK[:6] not in str(refused.value)


def test_only_the_variables_that_set_a_setting_are_named(file):
    environment = {"HZ_CACHE_DIR": "/x", "HZ_CLAUDE_HOME": "/y", f"{env_prefix('pair')}LOW": "9"}
    _, then = of_setting(problem_of(PairSettings, low=9), [(PairSettings, "pair")], environment)
    assert then == f"Look at [pair] in: {env_prefix('pair')}LOW."
    _, then = of_setting(problem_of(TeamSettings, layer="No Layer"), [(TeamSettings, "team")], {"HZ_CACHE_DIR": "/x"})
    assert "HZ_" not in then
    assert "hz system config show" in then


def test_an_example_of_the_setting_stands_where_its_own_check_said_more(file):
    file.write_text("[team]\n")
    problem = problem_of(TeamSettings, repository=f"http://me:{MARK}@github.com/me/x")
    wrong, _ = of_setting(problem, [(TeamSettings, "team")], {})
    assert wrong == "team.repository: this value is not valid; for example https://github.com/example/team.git"


def test_values_that_only_together_are_wrong_name_the_table(file):
    file.write_text("[pair]\nlow = 9\n")
    wrong, then = of_setting(problem_of(PairSettings, low=9), [(PairSettings, "pair")], {})
    assert (wrong, then) == ("pair: these settings don't fit together", f"Look at [pair] in: {file}.")


def test_a_variable_that_is_no_json_is_named(monkeypatch):
    variable = f"{env_prefix('pair')}NAMES"
    monkeypatch.setenv(variable, MARK)
    with pytest.raises(SettingsError) as caught:
        Config.empty().settings(PairSettings, "pair")
    wrong, then = of_setting(caught.value, [(PairSettings, "pair")], {variable: MARK})
    assert wrong == f"pair.names: the environment variable {variable} holds no JSON"
    assert then == f"Correct it, or run `unset {variable}`."


def test_what_a_project_may_not_set_is_not_corrected_in_its_file(file, tmp_path, monkeypatch):
    file.write_text('[hz]\nui_port = "x"\nlog_level = "INFO"\n')
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text(f'[hz]\nui_port = 8000\nlog_level = "{SECRET}"\n')
    monkeypatch.chdir(project)
    assert f"in {file}." in at_start(problem_of(Settings, ui_port="x"), {})[1]
    assert f"in {project / 'hz.toml'}." in at_start(problem_of(Settings, log_level=SECRET), {})[1]


def test_the_refusal_itself_holds_no_value(file):
    """Whatever prints, logs or raises it further: neither its text nor its traceback nor its errors have the value."""
    file.write_text(f'[team]\nrepository = "http://me:{MARK}@github.com/me/x"\n')
    with pytest.raises(ValidationError) as caught:
        Config.load().settings(TeamSettings, "team")
    told = "".join(traceback.format_exception(caught.value)) + repr(caught.value.errors()) + caught.value.json()
    assert MARK not in told
    assert "this value is not valid; for example https://github.com/example/team.git" in told
    assert (caught.value.__cause__, caught.value.__context__) == (None, None)


def test_a_refusal_told_twice_says_the_same():
    once = without_value(problem_of(TeamSettings, repository="http://{x}"), TeamSettings.model_fields)
    assert without_value(once).errors() == once.errors()
