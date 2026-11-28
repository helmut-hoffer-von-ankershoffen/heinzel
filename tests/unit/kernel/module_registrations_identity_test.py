"""Module keeps its published path while its registrations live in mixins (refactor 0.9.59, K1e1 and K1e2)."""

import inspect
import pickle
import re
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel.kernel import Module
from heinzel.kernel import _lets as published_lets
from heinzel.kernel import _module as published
from heinzel.spec import _module_registrations as registrations

pytestmark = pytest.mark.unit


def test_module_keeps_its_published_path_and_pickles_as_itself() -> None:
    assert Module is published.Module
    assert (Module.__module__, Module.__qualname__) == ("heinzel.kernel._module", "Module")
    assert issubclass(Module, registrations.CodeRegistrations)
    assert pickle.loads(pickle.dumps(Module)) is Module  # noqa: S301 - locally serialized class


@pytest.mark.parametrize(
    "name",
    ["OperationLet", "JobLet", "ProviderLet", "ServiceLet", "SettingsLet", "InfoLet", "HealthLet", "CredentialLet"],
)
def test_the_historical_namespace_keeps_the_let_types(name: str) -> None:
    assert getattr(published, name) is getattr(published_lets, name)


def test_the_service_pattern_is_one_object_at_both_paths() -> None:
    assert published.SERVICE_PATTERN is registrations.SERVICE_PATTERN


def test_a_patched_name_pattern_on_the_published_path_still_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(published, "NAME_PATTERN", re.compile(r"^[a-z_]+$"))
    module = Module("example", "An example.")

    assert module.credential("api_token", purpose="A token.").name == "api_token"


def test_a_patched_duration_parser_on_the_published_path_still_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(published, "parse_duration", lambda _value: timedelta(minutes=7))
    module = Module("example", "An example.")

    @module.job(every="1h")
    def tick() -> None:
        """Tick."""

    (job,) = [let for let in module.lets if isinstance(let, published.JobLet)]
    assert (job.every, job.timeout) == (timedelta(minutes=7), timedelta(minutes=7))


def test_the_ai_registrations_inject_the_published_types() -> None:
    from heinzel.kernel import _config, _prompter
    from heinzel.kernel.ai import _playbooks, _skills
    from heinzel.services.ai import _module_registrations as ai

    assert issubclass(Module, ai.AiRegistrations)
    assert ai.PlaybookSetup is _playbooks.PlaybookSetup is published.PlaybookSetup
    assert ai.Prompter is _prompter.Prompter
    assert ai.ConfigEditor is _config.ConfigEditor
    assert ai.PlaybookLet is _playbooks.PlaybookLet
    assert ai.SkillLet is _skills.SkillLet
    assert ai.templates_in is _playbooks.templates_in
    assert ai.skills_in is _skills.skills_in


def test_a_patched_setup_phase_list_on_the_published_path_still_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(published, "SETUP_PHASES", ("work",))
    module = Module("example", "An example.")

    with pytest.raises(ValueError, match="is not one of work"):
        module.setup(phase="connect")


def test_patched_template_and_skill_readers_on_the_published_path_still_apply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[object] = []
    monkeypatch.setattr(published, "templates_in", lambda templates: seen.append(templates) or ())
    monkeypatch.setattr(published, "skills_in", lambda source: seen.append(source) or ())
    module = Module("example", "An example.")

    playbook = module.playbook("Show an example.", templates=[tmp_path], setup=False)

    assert playbook.templates == ()
    assert module.skill(tmp_path) == ()
    assert seen == [[tmp_path], tmp_path]


def test_the_playbook_setup_step_asks_for_the_published_services() -> None:
    from heinzel.kernel import _config, _prompter

    module = Module("example", "An example.")
    module.playbook("Show an example.")

    (step,) = [let for let in module.lets if isinstance(let, published.SetupLet)]
    hints = inspect.get_annotations(step.func, eval_str=True)
    assert hints == {
        "playbooks": published.PlaybookSetup,
        "prompter": _prompter.Prompter,
        "editor": _config.ConfigEditor,
        "return": None,
    }
    assert step.func.__qualname__ == "example.playbook_setup"


LOOK_NAMES = (
    "ActionLet",
    "NavLet",
    "SignalLet",
    "SoundscapeLet",
    "StatusLet",
    "ThemeLet",
    "ThemeSignals",
    "ViewLet",
    "WidgetLet",
    "MAX_PER_MODULE",
    "parse_duration",
    "sourced_themes",
    "sourced_soundscapes",
)


@pytest.mark.parametrize("name", LOOK_NAMES)
def test_the_look_registrations_use_the_published_objects(name: str) -> None:
    from heinzel.services.look import _module_registrations as look

    assert issubclass(Module, look.LookRegistrations)
    assert getattr(look, name) is getattr(published, name)
    assert published._named is look.contribution_name


@pytest.mark.parametrize("method", ["theme", "soundscape", "signals", "status", "widget", "action", "view", "nav"])
def test_the_look_methods_moved_out_of_the_kernel_module(method: str) -> None:
    from heinzel.services.look import _module_registrations as look

    assert method not in vars(Module)
    assert getattr(Module, method) is vars(look.LookRegistrations)[method]


def test_patched_look_readers_on_the_published_path_still_apply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[object] = []
    monkeypatch.setattr(published, "sourced_themes", lambda source: seen.append(source) or ())
    monkeypatch.setattr(published, "sourced_soundscapes", lambda source: seen.append(source) or ())
    monkeypatch.setattr(published, "MAX_PER_MODULE", {**published.MAX_PER_MODULE, "action": 0})
    monkeypatch.setattr(published, "_named", lambda _name, _view: "patched")
    module = Module("example", "An example.")

    assert module.theme(tmp_path) == ()
    assert module.soundscape(tmp_path) == ()
    assert seen == [tmp_path, tmp_path]
    with pytest.raises(ValueError, match="offers 0 action contributions already"):
        module.action("go", label="Go", icon="clock", effect=published.Navigate(path="/doctor"))

    @module.widget(source="clock")
    def _view(_result: object) -> None:
        return None

    assert [let.name for let in module.lets if isinstance(let, published.WidgetLet)] == ["patched"]
