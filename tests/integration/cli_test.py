"""CLI head -> kernel -> modules -> services, with real collaborators and file I/O. Offline."""

import importlib.metadata
import json
import re
import subprocess
import sys
import types
import urllib.error
from pathlib import Path
from typing import Annotated

import click
import pytest
import typer
from pydantic import BaseModel, Field
from typer.testing import CliRunner

from heinzel import Config, HeinzelError, Module, NotSupportedError, OperationLet, Prompter, Settings, __version__
from heinzel.heads.cli import build
from heinzel.kernel import ReleaseCache
from heinzel.kernel._exposure import restricts
from heinzel.modules.system import _github
from heinzel.modules.system import _service as system_service
from heinzel.testing import process_hang
from tests._versions import stable_latest

pytestmark = pytest.mark.integration

runner = CliRunner()
SKILLS = Path(__file__).resolve().parents[2] / "agent-skills" / "skills"  # the skills `system agent install` ships


class Greeting(BaseModel):
    text: str
    times: int


def example_modules() -> dict[str, Module]:
    example = Module("example", "An example.")

    @example.operation
    def greet(
        name: Annotated[str, Field(description="Who to greet.")],
        times: Annotated[int, Field(description="How often.")] = 1,
    ) -> Greeting:
        """Greet someone."""
        return Greeting(text=f"Hello, {name}!", times=times)

    @example.operation
    def fail() -> None:
        """Always fail."""
        msg = "this went wrong"
        raise HeinzelError(msg)

    @example.info
    def section() -> dict[str, str]:
        return {"greeting": "hi"}

    ping = Module("ping", "Ping.")

    @ping.operation
    def ping_() -> str:
        """Answer with pong."""
        return "pong"

    return {"example": example, "example__ping": ping}


@pytest.fixture
def app(make_kernel):
    return build(make_kernel(builtins=True, **example_modules()))


def test_version(app):
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert lines[0] == f"hz {__version__}"
    assert lines[1] == "repository https://github.com/helmut-hoffer-von-ankershoffen/heinzel"  # from its metadata
    assert lines[2].startswith("python ")
    assert "plugin heinzel-test 9.9.9" in lines  # no Project-URL, no link


def test_version_info_and_modules_show_where_a_plugin_was_installed_from(app, monkeypatch):
    record = {"url": "file:///srv/example", "vcs_info": {"commit_id": "0123456789abcdef"}, "subdirectory": "p"}
    original = importlib.metadata.distribution

    def distribution(name):
        if name != "heinzel-test":
            return original(name)
        return fake

    fake = types.SimpleNamespace(
        read_text=lambda _file: json.dumps(record), files=None, metadata={"Name": "heinzel-test"}
    )
    everything = importlib.metadata.distributions
    monkeypatch.setattr(importlib.metadata, "distribution", distribution)
    # Listing modules searches all installed packages once instead of asking for each by name.
    monkeypatch.setattr(importlib.metadata, "distributions", lambda **kw: everything(**kw) if kw else [fake])
    source = "/srv/example#subdirectory=p (commit 0123456)"
    assert f"plugin heinzel-test 9.9.9 {source}" in runner.invoke(app, ["--version"]).output.splitlines()
    info = json.loads(runner.invoke(app, ["system", "info", "--json"]).output)
    [plugin] = info["plugins"]
    assert (plugin["installed_from"], plugin["repository"]) == (source, None)  # the homepage stays its own field
    assert next(m for m in info["modules"] if m["qualname"] == "example")["installed_from"] == source


RELEASE = {
    "tag_name": "v9.0.0",
    "html_url": "https://github.com/org/heinzel/releases/tag/v9.0.0",
    "draft": False,
    "prerelease": False,
}


def fake_release_source(monkeypatch, answer):
    """The GitHub releases API answering `answer` (raising it if it is an exception); the suite stays offline."""

    def get_json(url, token, timeout):
        assert url == f"{_github.GITHUB_API}/repos/{system_service.DEFAULT_REPOSITORY}/releases/latest"
        assert (token, timeout) == (None, system_service.RELEASE_TIMEOUT)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(_github, "get_json", get_json)


def test_system_release_reports_a_newer_release_and_caches_it(app, monkeypatch):
    fake_release_source(monkeypatch, RELEASE)
    check = json.loads(runner.invoke(app, ["system", "release", "--json"]).output)
    assert (check["current"], check["latest"], check["update_available"]) == (__version__, "9.0.0", True)
    text = runner.invoke(app, ["system", "release"], env={"COLUMNS": "200"}).output
    assert (
        f"hz 9.0.0 is available (installed {__version__}): hz system update\nWhat's new: hz system changelog --newer"
        in text
    )
    assert ReleaseCache(Settings().cache_dir).latest == "9.0.0"


@pytest.mark.parametrize("installed", ["0.9.98", "0.9.99rc1"])
def test_system_release_says_when_hz_is_up_to_date(app, monkeypatch, installed):
    """An rc is never Latest (ADR 0114): an installed rc is up to date against the previous final."""
    monkeypatch.setattr(system_service, "__version__", installed)
    latest = stable_latest(installed)
    fake_release_source(monkeypatch, {**RELEASE, "tag_name": f"v{latest}"})
    result = runner.invoke(app, ["system", "release"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert f"hz {installed} is up to date; the latest release is {latest}." in result.output


def test_system_release_offline_is_a_warning_not_a_failure(app, monkeypatch):
    fake_release_source(monkeypatch, urllib.error.URLError("no route to host"))
    result = runner.invoke(app, ["system", "release"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "Warning: Could not ask" in result.output
    assert "(no route to host)" in result.output
    assert json.loads(runner.invoke(app, ["system", "release", "--json"]).output)["latest"] is None


def test_help_lists_modules_in_expert_mode(make_kernel):
    app = build(make_kernel(builtins=True, settings_=Settings(expert=True), **example_modules()))
    result = runner.invoke(app, ["--help"])
    assert all(name in result.output for name in ("system", "plugin", "example"))
    assert "hz system expert on" not in result.output


def top_level(app: typer.Typer, *args: str) -> set[str]:
    """The command names a help screen lists, from the first word of each row of its boxes."""
    rows = [line.strip("│ ").split(" ")[0] for line in runner.invoke(app, [*args, "--help"]).output.splitlines()]
    return {row for row in rows if row and row.isascii() and row[0].isalpha()}


def test_help_lists_only_everyday_commands_and_says_how_many_are_hidden(app, make_kernel):
    screen = runner.invoke(app, []).output
    assert {"join", "setup", "ui", "system", "team", "org", "heinzel"} <= top_level(app)
    assert "workflow" not in top_level(app)  # the old name runs, hidden (ADR 0051)
    assert "example" not in top_level(app)  # a module of expert operations only
    assert top_level(app, "system") >= {"doctor", "update", "expert"}
    assert not top_level(app, "system") & {"info", "config", "plugin", "serve", "changelog"}
    assert top_level(app, "heinzel") >= {"list", "show", "drafts", "wake"}
    assert "graph" not in top_level(app, "heinzel")
    kernel = make_kernel(builtins=True, **example_modules())
    expert = sum(
        let.audience == "expert"
        for _, let in kernel.lets(OperationLet)
        if kernel.available(let.func) and not restricts(let.heads, "cli")
    )
    hidden = expert + 14  # The expert commands mounted directly under hz system serve (+3: mcp-owned-*, 4pih.3).
    last = screen.strip().splitlines()[-1].strip()
    headline = re.search(r"(\d+) more commands for experts are hidden; hz system expert on lists them\.", screen)
    assert headline is not None
    assert int(headline[1]) == hidden
    assert last.startswith(f"v{__version__}")
    assert last.endswith("🐻 built with AI in Berlin")


def test_a_group_that_hides_commands_says_how_many(app):
    last = runner.invoke(app, ["heinzel", "--help"]).output.strip().splitlines()[-1].strip()
    assert re.fullmatch(r"\d+ more commands? for experts (are|is) hidden; hz system expert on lists them\.", last)
    assert "are hidden" not in runner.invoke(app, ["system", "plugin", "--help"]).output  # hides nothing itself


def test_hidden_commands_run_and_have_help(app):
    assert runner.invoke(app, ["example", "greet", "Ada", "--json"]).exit_code == 0
    assert json.loads(runner.invoke(app, ["system", "info", "--json"]).output)["version"] == __version__
    result = runner.invoke(app, ["system", "plugin", "--help"])
    assert result.exit_code == 0
    assert "list" in top_level(app, "system", "plugin")  # inside a hidden group, help lists what it holds


def complete(app: typer.Typer, line: str) -> list[str]:
    """What zsh completion offers for the last word of `line`."""
    env = {"_HZ_COMPLETE": "complete_zsh", "_TYPER_COMPLETE_ARGS": line, "_TYPER_COMPLETE_TESTING": "1"}
    output = runner.invoke(app, [], env=env, prog_name="hz").output
    return re.findall(r'"([a-z][a-z-]*)":', output)


def test_completion_offers_expert_commands_only_in_expert_mode(make_kernel):
    everyday = complete(build(make_kernel(builtins=True)), "hz system ")
    assert "doctor" in everyday
    assert "info" not in everyday
    assert "serve" not in everyday
    expert = complete(build(make_kernel(builtins=True, settings_=Settings(expert=True))), "hz system ")
    assert {"doctor", "info", "serve"} <= set(expert)


def test_expert_on_and_off_write_the_user_setting_and_change_help(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    app = build(make_kernel(builtins=True))
    assert json.loads(runner.invoke(app, ["system", "expert", "--json"]).output)["expert"] is False
    assert "Expert mode is off" in runner.invoke(app, ["system", "expert"]).output
    result = runner.invoke(app, ["system", "expert", "on"])
    assert result.exit_code == 0, result.output
    assert "Expert mode is on" in result.output
    config = tmp_path / "config.toml"
    assert "expert = true" in config.read_text(encoding="utf-8")
    assert json.loads(runner.invoke(app, ["system", "expert", "--json"]).output)["expert"] is True  # same process
    kernel = make_kernel(builtins=True, settings_=Config.load().settings(Settings, "hz"))
    assert "info" in top_level(build(kernel), "system")  # the next `hz` lists everything
    assert runner.invoke(app, ["system", "expert", "off"]).exit_code == 0
    assert "expert = false" in config.read_text(encoding="utf-8")


def test_expert_mode_says_when_the_environment_wins(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("HZ_EXPERT", "1")
    result = json.loads(runner.invoke(build(make_kernel(builtins=True)), ["system", "expert", "off", "--json"]).output)
    assert result["expert"] is True
    assert "HZ_EXPERT" in result["note"]
    assert result["next"] == ["unset HZ_EXPERT"]
    text = runner.invoke(build(make_kernel(builtins=True)), ["system", "expert"]).output  # said without a change too
    assert "HZ_EXPERT=1 in your environment decides the mode" in text
    assert "hz system expert off" not in text


def test_expert_mode_names_the_hz_config_file_that_wins(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    explicit = tmp_path / "team.toml"
    explicit.write_text("[hz]\nexpert = true\n", encoding="utf-8")
    monkeypatch.setenv("HZ_CONFIG", str(explicit))
    result = json.loads(runner.invoke(build(make_kernel(builtins=True)), ["system", "expert", "off", "--json"]).output)
    assert result["expert"] is True
    assert str(explicit) in result["note"]
    assert "HZ_EXPERT" not in result["note"]


def test_a_project_file_cannot_turn_expert_mode_on(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "hz.toml").write_text("[hz]\nexpert = true\n", encoding="utf-8")
    assert Config.load().settings(Settings, "hz").expert is False


def test_the_generated_reference_lists_every_command_and_marks_the_expert_ones(make_kernel):
    app = build(make_kernel(builtins=True), plain=True)
    assert {"info", "serve", "doctor"} <= top_level(app, "system")
    help_text = " ".join(runner.invoke(app, ["system", "--help"]).output.split())
    assert "info (expert) Show versions" in help_text
    assert "doctor Check that Heinzelmännchen and its modules are healthy." in help_text
    assert "serve (expert)" in help_text
    assert "are hidden" not in runner.invoke(app, ["--help"]).output  # nothing is


def test_system_info_json(app):
    result = runner.invoke(app, ["system", "info", "--json"])
    assert result.exit_code == 0, result.output
    info = json.loads(result.output)
    assert info["version"] == __version__
    assert info["sections"] == {  # an empty section is left out
        "example": {"greeting": "hi"},
        "system.capability": {
            "ai.access test → ai-access:read": "claude-code → api.anthropic.com",
            "document read → documents:read": "optional: not connected: no adapter bound",
            "heinzel calendar-named → calendar:read": "optional: not connected: no adapter bound",
            "heinzel calendar-beside → calendar:read": "optional: not connected: no adapter bound",
            "heinzel files-find → files:read": "optional: not connected: no adapter bound",
            "heinzel files-named → files:read": "optional: not connected: no adapter bound",
            "heinzel files-content → files:read": "optional: not connected: no adapter bound",
            "mail new → mail:read": "optional: not connected: no adapter bound",
            "mail show → mail:read": "optional: not connected: no adapter bound",
            "mail whom → mail:read": "optional: not connected: no adapter bound",
            "mail post-answer → mail:read,write": "optional: not connected: no adapter bound",
            "mail answer-in-sent → mail:read": "optional: not connected: no adapter bound",
            "document search → documents:read": "optional: not connected: no adapter bound",
            "org agenda → calendar:read": "optional: not connected: no adapter bound",
            "org calendar-contract → calendar:read": "optional: not connected: no adapter bound",
            "org meetings → calendar:read": "optional: not connected: no adapter bound",
            "org calendar → calendar:read": "optional: not connected: no adapter bound",
            "org calendar-selection → calendar:read": "optional: not connected: no adapter bound",
            "org attention-events → calendar:read": "optional: not connected: no adapter bound",
            "org reminder-agenda → calendar:read": "optional: not connected: no adapter bound",
            "org invitation-events → calendar:read": "optional: not connected: no adapter bound",
            "org invitation-event → calendar:read": "optional: not connected: no adapter bound",
            "org attention-send → mail:write": "optional: not connected: no adapter bound",
            "org attention-move → calendar:write": "optional: not connected: no adapter bound",
            "org attention-respond → calendar:write": "optional: not connected: no adapter bound",
            "org calendar-answer → calendar:write": "optional: not connected: no adapter bound",
            "org calendars → calendar:read": "optional: not connected: no adapter bound",
            "org coming → calendar:read": "optional: not connected: no adapter bound",
            "org free → calendar:read": "optional: not connected: no adapter bound",
            "suggest send → tracker:write": "optional: not connected: no tracker is chosen for Suggest a change",
            "suggest list → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
            "suggest look → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
            "system.runner ask → agent-runner:read": "claude-code → api.anthropic.com",
            "system.runner.chat send → agent-runner:read": "claude-code → api.anthropic.com",
            "tracker list → tracker:read": "optional: not connected: no adapter bound",
            "tracker show → tracker:read": "optional: not connected: no adapter bound",
            "tracker file → tracker:write": "optional: not connected: no adapter bound",
            "tracker note → tracker:read,write": "optional: not connected: no adapter bound",
        },
    }
    assert {m["qualname"] for m in info["modules"]} >= {"system", "system.changelog", "system.plugin", "example.ping"}


def test_system_info_rendered(app):
    result = runner.invoke(app, ["system", "info"])
    assert result.exit_code == 0, result.output
    assert "HZ_LOG_LEVEL" in result.output
    assert "example" in result.output


def test_changelog_reads_repository_changelog(app):
    result = runner.invoke(app, ["system", "changelog", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output).startswith("# Changelog")


def test_arguments_options_and_json(app):
    result = runner.invoke(app, ["example", "greet", "Ada", "--times", "2", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"text": "Hello, Ada!", "times": 2}


def test_default_rendering_of_models(app):
    result = runner.invoke(app, ["example", "greet", "Ada"])
    assert "Hello, Ada!" in result.output


def test_submodule_with_single_namesake_operation_collapses(app):
    result = runner.invoke(app, ["example", "ping"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "pong"


def test_heinzel_errors_exit_with_code_1(app):
    result = runner.invoke(app, ["example", "fail"])
    assert result.exit_code == 1
    assert "this went wrong" in result.output


def test_a_collapsed_module_with_a_setup_step_keeps_its_exit_codes(make_kernel):
    """A setup step leaves the module's command as it is: `hz gauge VALUE`, with its own exit codes (ADR 0032)."""
    gauge = Module("gauge", "Gauges.")

    @gauge.operation(exit_code=lambda ok: 0 if ok else 3)
    def gauge_(value: int) -> bool:
        """Whether the value is in range."""
        if value < 0:
            msg = "negative"
            raise HeinzelError(msg)
        return value < 10

    @gauge.setup
    def setup(prompter: Prompter) -> None:
        """Say hi."""
        prompter.say("hi")

    app = build(make_kernel(builtins=True, gauge=gauge))
    assert runner.invoke(app, ["gauge", "1"]).exit_code == 0
    assert runner.invoke(app, ["gauge", "12"]).exit_code == 3
    assert runner.invoke(app, ["gauge", "12", "--json"]).exit_code == 3
    assert runner.invoke(app, ["gauge", "--", "-1"]).exit_code == 1
    assert runner.invoke(app, ["gauge", "many"]).exit_code == 2


def test_plugin_list_shows_plugin_modules(app):
    result = runner.invoke(app, ["system", "plugin", "list", "--json"])
    [plugin] = json.loads(result.output)
    assert (plugin["distribution"], plugin["version"], plugin["modules"]) == (
        "heinzel-test", "9.9.9", ["example", "example.ping"]
    )  # fmt: skip
    assert (plugin["name"], plugin["enabled"], plugin["first_party"]) == ("test", True, False)


def fake_github(monkeypatch, answer):
    """GitHub's search API answering `answer` (raising it if it is an exception); the suite stays offline."""
    from heinzel.modules.system.plugin import _service

    def get_json(url, token, timeout):
        assert token is None
        if isinstance(answer, Exception):
            raise answer
        if "/contents/plugins" in url:
            return []
        if "/contents/pyproject.toml" in url:
            import base64

            content = '[project]\nname="heinzel-crm"\ndescription="Customers and [bold]deals[/bold]."\n'
            content += '[project.entry-points."heinzel.modules"]\ncrm="heinzel_crm"\n'
            return {"encoding": "base64", "content": base64.b64encode(content.encode()).decode()}
        return answer

    for name in ("GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_PLUGIN__GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        _service, "github_getter", lambda token: lambda path: get_json(f"https://api.github.com/{path}", token, 10)
    )
    monkeypatch.setenv("HZ_SYSTEM_PLUGIN__CATALOG_SOURCES", "[]")


CRM = {
    "name": "heinzel-crm",
    "full_name": "someone/heinzel-crm",
    "description": "Customers and [bold]deals[/bold].",
    "html_url": "https://github.com/someone/heinzel-crm",
    "stargazers_count": 7,
}


def test_plugin_search_lists_first_party_and_community_plugins(app, monkeypatch):
    fake_github(monkeypatch, {"items": [CRM]})
    result = runner.invoke(app, ["system", "plugin", "search", "--json"])
    assert result.exit_code == 0, result.output
    found = json.loads(result.output)
    assert [(p["name"], p["source"], p["community"], p["install_spec"]) for p in found["plugins"]] == [
        ("heinzel-crm", "github", True, "heinzel-crm @ git+https://github.com/someone/heinzel-crm"),
    ]
    assert found["warnings"] == []


def test_plugin_search_says_community_plugins_run_with_your_rights(app, monkeypatch):
    fake_github(monkeypatch, {"items": [CRM]})
    result = runner.invoke(app, ["system", "plugin", "search", "--format", "text"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "community, GitHub" in result.output
    assert "[bold]" in result.output  # text from GitHub is printed literally, not as markup (short: tables wrap in CI)
    assert "heinzel-crm" in result.output  # the install spec itself is checked in the --json tests
    assert "Plugins run with your rights." in result.output


def test_plugin_search_offline_shows_first_party_plugins_and_a_warning(app, monkeypatch):
    fake_github(monkeypatch, OSError("network is unreachable"))
    result = runner.invoke(app, ["system", "plugin", "search", "--json"])
    assert result.exit_code == 0, result.output
    found = json.loads(result.output)
    assert found["plugins"] == []
    assert found["warnings"] == ["Topic search is unavailable; showing configured catalogs and cached metadata."]


def test_plugin_search_help_says_it_queries_github(app):
    result = runner.invoke(app, ["system", "plugin", "search", "--help"])
    assert "by querying the GitHub API" in " ".join(result.output.split())  # the help wraps at the pinned width


def test_plugin_remove_refuses_heinzel_itself(app):
    result = runner.invoke(app, ["system", "plugin", "remove", "heinzel"])
    assert result.exit_code == 1


def test_disabled_modules_disappear(make_kernel):
    settings = Settings(disabled_modules=frozenset({"example"}))
    app = build(make_kernel(builtins=True, settings_=settings, **example_modules()))
    assert runner.invoke(app, ["example", "greet", "Ada"]).exit_code != 0


def test_python_module_entry_point():
    result = subprocess.run(
        [sys.executable, "-m", "heinzel", "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    assert result.stdout.splitlines()[0] == f"hz {__version__}"


def test_plugins_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("HZ_PLUGINS_ENABLED", "false")
    result = subprocess.run(
        [sys.executable, "-m", "heinzel", "system", "plugin", "list", "--json"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    assert json.loads(result.stdout) == []


def test_system_modules_rendered(app):
    result = runner.invoke(app, ["system", "modules"])
    assert result.exit_code == 0, result.output
    assert "system.changelog" in result.output


def test_changelog_rendered(app):
    result = runner.invoke(app, ["system", "changelog"])
    assert result.exit_code == 0, result.output
    assert "Changelog" in result.output


def test_config_layers_files_and_environment(tmp_path, monkeypatch):
    """Through a real `python -m heinzel` process: user file < project hz.toml < environment."""
    user = tmp_path / "user"
    user.mkdir()
    (user / "config.toml").write_text(
        '[hz]\nlog_level = "INFO"\ndisabled_modules = ["system.plugin"]\n', encoding="utf-8"
    )
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text('[hz]\nlog_level = "ERROR"\n', encoding="utf-8")
    # The child reads real configuration, but its settings inventory needs no installed plugins or external CLIs.
    monkeypatch.setenv("HZ_PLUGINS_ENABLED", "false")
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    monkeypatch.setenv("HZ_CONFIG_HOME", str(user))

    def show() -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, "-m", "heinzel", "system", "config", "show", "--json"],
            capture_output=True, text=True, check=True, timeout=process_hang(), cwd=project,
        )  # fmt: skip
        report = json.loads(result.stdout)
        assert [f["scope"] for f in report["files"] if f["exists"]] == ["user", "project"]
        return {s["key"]: s["value"] for s in report["settings"] if s["section"] == "hz"}

    file_settings = show()
    assert file_settings["log_level"] == "ERROR"
    assert file_settings["disabled_modules"] == ["system.plugin"]
    monkeypatch.setenv("HZ_LOG_LEVEL", "DEBUG")
    assert show()["log_level"] == "DEBUG"


def test_config_init(app, tmp_path):
    target = tmp_path / "config.toml"
    result = runner.invoke(app, ["system", "config", "init", "--path", str(target)])
    assert result.exit_code == 0, result.output
    assert target.is_file()
    assert runner.invoke(app, ["system", "config", "init", "--path", str(target)]).exit_code == 1


def test_config_show_rendered(app):
    result = runner.invoke(app, ["system", "config", "show"])
    assert result.exit_code == 0, result.output
    assert "HZ_LOG_LEVEL" in result.output


def test_agent_install(make_kernel, monkeypatch, tmp_path):
    monkeypatch.setenv("HZ_SYSTEM_AGENT__SKILL_DIRS", json.dumps([str(tmp_path / "skills")]))
    app = build(make_kernel(builtins=True))
    result = runner.invoke(app, ["system", "agent", "install", "--json"])
    assert result.exit_code == 0, result.output
    shipped = {skill.parent.name for skill in SKILLS.glob("*/SKILL.md")}
    assert shipped
    assert {Path(i["target"]).name for i in json.loads(result.output)} == shipped
    assert (tmp_path / "skills" / "hz-init" / "SKILL.md").is_file()


def test_disabling_a_module_hides_operations_that_depend_on_it(make_kernel):
    class Clock:
        pass

    provider, consumer = Module("provider", "p"), Module("consumer", "c")
    provider.service(Clock)

    @consumer.operation
    def tick(clock: Clock) -> str:
        """Tick."""
        return "tick"

    @consumer.operation
    def ping() -> str:
        """Ping."""
        return "pong"

    settings = Settings(disabled_modules=frozenset({"provider", "system.plugin"}))
    app = build(make_kernel(builtins=True, settings_=settings, provider=provider, consumer=consumer))
    assert runner.invoke(app, ["consumer", "ping"]).output.strip() == "pong"
    assert runner.invoke(app, ["consumer", "tick"]).exit_code != 0
    assert runner.invoke(app, ["system", "update", "--help"]).exit_code == 0


def test_format_option_and_output_format_setting(app, monkeypatch):
    as_json = runner.invoke(app, ["example", "greet", "Ada", "--format", "json"])
    assert json.loads(as_json.output) == {"text": "Hello, Ada!", "times": 1}
    assert "Hello, Ada!" in runner.invoke(app, ["example", "greet", "Ada", "--format", "text"]).output


def test_output_format_setting_makes_json_the_default(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_OUTPUT_FORMAT", "json")

    app = build(make_kernel(builtins=True, settings_=Config.empty().settings(Settings, "hz"), **example_modules()))
    assert json.loads(runner.invoke(app, ["example", "greet", "Ada"]).output)["text"] == "Hello, Ada!"


def test_doctor_reports_and_exits_by_status(app):
    result = runner.invoke(app, ["system", "doctor", "--json"])
    report = json.loads(result.output)
    assert report["status"] in {"up", "degraded"}
    assert result.exit_code == 0
    assert {c["name"] for c in report["checks"]["system.doctor"]} >= {"python", "uv", "installation", "data_dir"}


def test_doctor_is_down_when_a_check_fails(make_kernel):
    from heinzel import Check, Status

    broken = Module("broken", "b")
    broken.health(lambda: [Check(name="db", status=Status.DOWN, detail="unreachable", fix="start it")])
    exploding = Module("exploding", "e")

    @exploding.health
    def boom() -> list[Check]:
        msg = "no"
        raise RuntimeError(msg)

    app = build(make_kernel(builtins=True, broken=broken, exploding=exploding))
    result = runner.invoke(app, ["system", "doctor"])
    assert result.exit_code == 1
    assert "down" in result.output
    report = json.loads(runner.invoke(app, ["system", "doctor", "--json"]).output)
    assert report["checks"]["exploding"][0]["detail"].startswith("RuntimeError at heinzel.")


def test_commands_are_sorted(app):
    root = typer.main.get_command(app)
    system = root.commands["system"]  # type: ignore[attr-defined]
    assert root.list_commands(None) == sorted(root.list_commands(None))  # type: ignore[arg-type]
    expected = [
        "agent",
        "bookmark",
        "capability",
        "changelog",
        "channel",
        "claude",
        "config",
        "connector",
        "credential",
        "daemon",
        "doctor",
        "expert",
        "info",
        "keep",
        "layer",
        "modules",
        "notify",
        "place",
        "plugin",
        "prerequisite",
        "release",
        "runner",
        "serve",
        "skill",
        "sound",
        "state",
        "theme",
        "tools",
        "ui",
        "uninstall",
        "update",
        "write",
    ]
    assert system.list_commands(None) == expected


def test_config_get_and_set_through_the_cli(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    assert runner.invoke(app, ["system", "config", "set", "hz.log_level", "ERROR"]).exit_code == 0
    assert "log_level" in (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert runner.invoke(app, ["system", "config", "set", "hz.log_level", "LOUD"]).exit_code == 1


def test_os_errors_are_one_line_messages(app, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["system", "config", "init", "--path", str(blocker / "config.toml")])
    assert result.exit_code == 1
    assert "Error:" in result.output
    assert "Traceback" not in result.output


def test_unexpected_errors_are_reported_as_bugs(make_kernel):
    broken = Module("broken", "b")

    @broken.operation
    def explode() -> None:
        """Explode."""
        msg = "No user ada@example.com"
        raise RuntimeError(msg)

    app = build(make_kernel(builtins=True, broken=broken))
    for arguments in (["broken", "explode"], ["broken", "explode", "--json"]):
        result = runner.invoke(app, arguments)
        assert result.exit_code == 1
        said = " ".join(result.output.split())
        assert "explode failed: RuntimeError at heinzel." in said
        assert "This is a bug" in said
        assert "ada@example.com" not in said, "its words may be somebody else's"


def test_a_connection_that_fails_names_no_address(make_kernel):
    """A network library's error is an OSError too, and its words hold the whole address it asked."""
    offline = Module("offline", "o")

    class HTTPError(OSError):
        """As `urllib` and `requests` raise it."""

    @offline.operation
    def ask() -> None:
        """Ask."""
        msg = "404 for https://calendar.example.com/ada@example.com/events"
        raise HTTPError(msg)

    result = runner.invoke(build(make_kernel(builtins=True, offline=offline)), ["offline", "ask", "--json"])
    said = json.loads(result.output)
    assert said["code"] == "os_error"
    assert said["error"].startswith("A connection failed: HTTPError at heinzel.")


def _failing(make_kernel):
    failing = Module("failing", "f")

    @failing.operation
    def refuse(kind: str = "heinzel") -> None:
        """Refuse."""
        if kind == "unsupported":
            capability, why = "code-host", "the API has no attachments"
            raise NotSupportedError(capability, "attach_file", why)
        if kind == "os":
            msg = "disk full \x1b[2J"
            raise OSError(msg)
        msg = "no such thing \u202e"
        raise HeinzelError(msg)

    return build(make_kernel(builtins=True, failing=failing))


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("heinzel", {"error": "no such thing \u202e"}),
        (
            "unsupported",
            {
                "error": "This code-host connector can't attach file: the API has no attachments.",
                "code": "not_supported",
                "capability": "code-host",
                "method": "attach_file",
            },
        ),
        ("os", {"error": "disk full \x1b[2J", "code": "os_error"}),
    ],
)
def test_a_failure_under_json_is_one_json_error_object_on_stderr(make_kernel, kind, body):
    """Scripts and agents read a failure as `{error, code}`, as REST and the web stream answer it (aj7c)."""
    result = CliRunner().invoke(_failing(make_kernel), ["failing", "refuse", "--kind", kind, "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    [line] = result.stderr.splitlines()
    assert json.loads(line) == body
    assert "\x1b" not in line
    assert "\u202e" not in line  # escaped, never sent raw to a terminal


def test_a_failure_as_text_still_says_error(make_kernel):
    result = CliRunner().invoke(_failing(make_kernel), ["failing", "refuse"])
    assert result.exit_code == 1
    assert "Error: no such thing" in result.stderr
    assert not result.stderr.lstrip().startswith("{")


def test_invalid_arguments_are_rejected_before_running(make_kernel):
    counting = Module("counting", "c")

    @counting.operation
    def count(n: Annotated[int, Field(ge=1, description="How many.")] = 1) -> int:
        """Count."""
        return n

    app = build(make_kernel(builtins=True, counting=counting))
    result = runner.invoke(app, ["counting", "count", "--n", "0"])
    assert result.exit_code == 1
    assert "greater than or equal to 1" in result.output


# Agent-ready: every operation's command takes --json. The servers are commands but no operations: they run until
# stopped and print no result to format.
# `hz chat` without a subcommand is the interactive chat, which prints no result either (ADR 0045).
SERVERS = {
    "hz system serve api",
    "hz system serve daemon",
    "hz system serve mcp",
    "hz system serve mcp-check",
    "hz system serve mcp-install",  # always prints its fixed JSON contract (4pih.1)
    "hz system serve mcp-install-project",
    "hz system serve mcp-check-project",  # always prints its fixed JSON contract (4pih.1)
    "hz system serve mcp-uninstall-project",
    "hz ui",
    "hz ui serve",
    "hz ui open",
    "hz chat",
}
SETUP: set[str] = set()  # `hz setup` and `hz join` take --json too (ADR 0032, amended)
# Native lifecycle commands. `app update` shares the installer callback with `app install`.
DESKTOP = {"hz app install", "hz app update", "hz app uninstall", "hz app refresh"}


def leaves_without_json(command, path: str = "hz") -> list[str]:
    """Paths of commands in a click tree that run something without a --json option: leaves, and groups that run a
    callback of their own when invoked without a subcommand."""
    has_json = any(
        "--json" in parameter.opts for parameter in command.params if isinstance(parameter, typer.core.TyperOption)
    )
    if isinstance(command, typer.core.TyperGroup):
        own = [] if has_json or not command.invoke_without_command or command.no_args_is_help else [path]
        subs = [leaf for name, sub in command.commands.items() for leaf in leaves_without_json(sub, f"{path} {name}")]
        return own + subs
    return [] if has_json else [path]


def test_finds_commands_without_json():
    app = typer.Typer()

    @app.command()
    def plain() -> None:
        """A command without --json."""

    @app.command()
    def other() -> None:
        """Another command without --json."""

    assert sorted(leaves_without_json(typer.main.get_command(app))) == ["hz other", "hz plain"]


def test_finds_groups_that_run_without_json():
    app = typer.Typer()
    running = typer.Typer(invoke_without_command=True)

    @running.callback()
    def run() -> None:
        """A group that runs something itself, without --json."""

    @running.command()
    def sub(json_output: Annotated[bool, typer.Option("--json")] = False) -> None:
        """A subcommand with --json."""

    app.add_typer(running, name="running")

    @app.command()
    def other(json_output: Annotated[bool, typer.Option("--json")] = False) -> None:
        """Keeps the root a group."""

    assert leaves_without_json(typer.main.get_command(app)) == ["hz running"]


def test_every_operation_accepts_json(make_kernel):
    app = build(
        make_kernel(
            builtins=True,
            **example_modules(),
        )
    )
    assert set(leaves_without_json(typer.main.get_command(app))) == SERVERS | SETUP | DESKTOP
    help_text = " ".join(click.unstyle(runner.invoke(app, ["--help"]).output).split())  # CI forces colours
    assert "Every operation accepts --json" in help_text
    assert (
        "Heinzelmännchen: Durable agents accelerating product teams, like the little elves from Cologne."
        not in help_text
    )


def test_the_cli_loads_no_serving_stack():
    """`hz` starts fast: FastAPI, MCP and uvicorn load only when `hz system serve` starts a server."""
    code = (
        "import sys\nimport heinzel.heads.cli as cli\nfrom heinzel.kernel import boot\ncli.build(boot())\n"
        "print(' '.join(sorted(m for m in ('fastapi', 'mcp', 'uvicorn') if m in sys.modules)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=process_hang()
    )
    assert result.stdout.strip() == ""
