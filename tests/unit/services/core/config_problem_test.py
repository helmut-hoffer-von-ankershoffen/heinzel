"""What a person reads about an invalid setting: which, where it is set and what to do, never its value."""

import pytest
from pydantic import BaseModel, ValidationError

from heinzel import HeinzelError, ModuleSettings
from heinzel.kernel import Config, Settings, user_config_dir
from heinzel.services.core import _config_problem
from heinzel.services.core._config_problem import NO_START, at_start, of_setting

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


def test_the_file_of_a_project_is_not_named_for_what_it_cannot_set(file, tmp_path, monkeypatch):
    file.write_text('[hz]\nui_port = "x"\nlog_level = "INFO"\n')
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text(f'[hz]\nui_port = 8000\nlog_level = "{SECRET}"\n')
    monkeypatch.chdir(project)
    assert f"in {file}." in at_start(problem_of(Settings, ui_port="x"), {})[1]
    assert f"in {project / 'hz.toml'}." in at_start(problem_of(Settings, log_level=SECRET), {})[1]


def test_a_problem_nobody_can_place_names_every_place(file):
    file.write_text("[hz]\n")
    _, then = at_start(problem_of(Settings, log_level=SECRET), {"HZ_UI_PORT": "1", "PATH": "/bin"})
    assert then == f"Look in: {file}, HZ_UI_PORT. {NO_START}"


def test_a_file_that_is_damaged_never_hides_the_problem(file):
    file.write_text("[hz")
    assert "Look in: HZ_UI_PORT." in at_start(problem_of(Settings, log_level=SECRET), {"HZ_UI_PORT": "1"})[1]
    with pytest.raises(HeinzelError, match="is not valid TOML") as caught:
        Config.load()
    assert at_start(caught.value, {}) == (str(caught.value), NO_START)


class NotesSettings(ModuleSettings):
    limit: int = 3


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
