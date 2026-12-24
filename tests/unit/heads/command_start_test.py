"""A command of Core starts without the plugins and loads them when it asks for what they may change (ADR 0169)."""

import json
import sys

import pytest

from heinzel import Module, Settings
from heinzel.heads.cli._completion import typed_words
from heinzel.heads.cli._mount import command_at, known_alone, looks_like_core, only_reads
from heinzel.kernel import boot
from heinzel.kernel._boot import JobKernel, plugins_later
from heinzel.testing import scaled
from tests._installed_plugins import Site

pytestmark = pytest.mark.unit

started = pytest.mark.timeout(scaled(120))  # each is a start of hz as a process, about a second
OPERATION = """
@module.operation
def hello(service: Service) -> str:
    '''Say who is there.'''
    return f"hello from {service.name}"
"""
EVERYDAY = OPERATION.replace("operation", 'operation(audience="everyday")')  # what help and completion show
FULL = """
import sys
from heinzel.heads import cli
from heinzel.heads.cli import _mount
_mount.looks_like_core = lambda arguments, completing: False
sys.argv[0] = "hz"
cli.main()
"""


@pytest.fixture
def site(tmp_path):
    site = Site(tmp_path)
    site.install("own", jobs=OPERATION)
    site.install("other")
    return site


def _both(site, *arguments, **environment):
    """What `hz ARGUMENTS` answers, which must be what a start with every plugin answers, and what it loaded."""
    full = site.python("-c", FULL, *arguments, **environment)
    done = site.python("-m", "heinzel", *arguments, **environment)
    assert (done.returncode, done.stdout, done.stderr) == (full.returncode, full.stdout, full.stderr)
    return done, site.loaded()


@started
def test_a_command_of_core_loads_no_plugin(site):
    done, loaded = _both(site, "system", "state", "status")
    assert (done.returncode, loaded) == (0, [])


@started
def test_a_command_that_may_change_something_has_every_plugin_before_it_runs(site):
    """An update replaces files: plugins loaded after it would be new ones in an old hz."""
    done, loaded = _both(site, "system", "channel")  # asks for no plugin itself
    assert (done.returncode, loaded) == (0, ["other", "own"])


@started
def test_one_that_shows_what_plugins_bring_loads_all(site):
    done, loaded = _both(site, "system", "modules")
    assert loaded == ["other", "own"]
    assert "other" in done.stdout


@started
def test_a_plugins_own_command_and_a_word_nobody_has_find_every_plugin(site):
    done, loaded = _both(site, "own", "hello")
    assert (done.stdout.strip(), loaded) == ("hello from own", ["other", "own"])
    done, loaded = _both(site, "system", "nobody")
    assert (done.returncode, loaded) == (2, ["other", "own"])


@started
def test_a_plugin_named_like_a_package_of_core_still_answers(site):
    """Core's package `telemetry` brings the command `report`, so the guess is wrong for such a plugin."""
    assert looks_like_core(["telemetry", "hello"])
    site.install("telemetry", jobs=OPERATION)
    done, loaded = _both(site, "telemetry", "hello")
    assert (done.stdout.strip(), loaded) == ("hello from telemetry", ["other", "own", "telemetry"])


@started
def test_with_plugins_switched_off_none_is_loaded_later_either(site):
    _, loaded = _both(site, "system", "modules", HZ_PLUGINS_ENABLED="false")
    assert loaded == []


@started
def test_a_broken_plugin_is_still_named_where_plugins_are_shown(site):
    site.install("other", before="raise RuntimeError('this plugin is broken')\n")
    done = site.python("-m", "heinzel", "system", "info")
    assert done.returncode == 0
    assert "other" in done.stdout
    assert "this plugin is broken" in done.stdout
    done = site.python("-m", "heinzel", "system", "state", "status")
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize(
    ("command", "reads"),
    [("system info", True), ("system update", False), ("system plugin add x", False), ("system doctor fix", False)],
)
def test_only_a_command_that_says_so_changes_nothing(command, reads):
    kernel = boot(builtin_only=True)
    only = command_at(kernel, command.split())
    assert only is not None
    assert only_reads(kernel, only) is reads


def test_a_group_run_as_one_reads_only_when_all_of_it_does():
    assert not only_reads(boot(builtin_only=True), frozenset({"system", "system.plugin"}))  # list reads, add does not


@pytest.mark.parametrize("arguments", ["system info", "org show", "heinzel list --json", "system nobody"])
def test_core_commands_look_like_core(arguments):
    assert looks_like_core(arguments.split())


@pytest.mark.parametrize(
    "arguments",
    [
        *("", "--version", "--json system info", "github list", "nobody"),  # none, options, a plugin's, nobody's
        *("ui serve", "chat list", "setup", "app open"),  # the head's own
        *("system --help", "system info -h"),  # help shows what is there
        *("system daemon status", "system serve mcp"),  # they run what plugins bring
    ],
)
def test_the_others_start_with_every_plugin(arguments):
    assert not looks_like_core(arguments.split())


SHELLS = {
    "zsh": lambda line: {"_TYPER_COMPLETE_ARGS": line},
    "fish": lambda line: {"_TYPER_COMPLETE_ARGS": line, "_TYPER_COMPLETE_FISH_ACTION": "get-args"},
    "bash": lambda line: {"COMP_WORDS": line, "COMP_CWORD": str(line.count(" "))},
}


def _tab(site, line, shell="zsh"):
    """What a Tab after `line` offers, which must be what a start with every plugin offers, and what it loaded."""
    done, loaded = _both(site, _HZ_COMPLETE=f"complete_{shell}", **SHELLS[shell](line))
    assert (done.returncode, done.stderr) == (0, "")
    return done.stdout, loaded


@started
@pytest.mark.parametrize("shell", SHELLS)
def test_a_tab_inside_a_group_of_core_loads_no_plugin(site, shell):
    offered, loaded = _tab(site, "hz system ", shell)
    assert loaded == []
    assert "doctor" in offered


@started
@pytest.mark.parametrize(
    ("line", "word"),
    [
        ("hz system doc", "doctor"),
        ("hz system plugin ", "add"),
        ("hz system info --j", "--json"),
        ("hz system nobody ", "doctor"),
        ("hz ui ", "open"),
        ("hz org ", "show"),
    ],
)
def test_deeper_words_options_and_typos_in_a_group_of_core_load_none_either(site, line, word):
    offered, loaded = _tab(site, line)
    assert loaded == []
    assert word in offered


@started
@pytest.mark.parametrize(
    ("line", "word"),
    [("hz ", "own"), ("hz ow", "own"), ("hz own ", "hello"), ("hz setup ", "org"), ("hz chat ", "send")],
)
def test_a_tab_where_a_plugin_may_stand_loads_every_plugin(site, line, word):
    site.install("own", jobs=EVERYDAY)
    offered, loaded = _tab(site, line)
    assert loaded == ["other", "own"]
    assert f'"{word}"' in offered


@started
def test_a_tab_after_a_plugin_named_like_a_package_of_core_still_answers(site):
    """Core's package `telemetry` brings no group, so with Core alone nothing would follow this word."""
    site.install("telemetry", jobs=EVERYDAY)
    offered, loaded = _tab(site, "hz telemetry ")
    assert loaded == ["other", "own", "telemetry"]
    assert '"hello"' in offered


@started
def test_a_plugin_named_like_a_group_of_core_adds_nothing_to_it(site):
    """Were its submodule there, a Tab that loads no plugin would leave it out."""
    site.install("org", jobs="from . import extra")
    site.submodule("org", "extra", EVERYDAY.replace("Service", "Kernel").replace("service.name", "'extra'"))
    full = site.python("-c", FULL, _HZ_COMPLETE="complete_zsh", _TYPER_COMPLETE_ARGS="hz org ")
    done = site.python("-m", "heinzel", _HZ_COMPLETE="complete_zsh", _TYPER_COMPLETE_ARGS="hz org ")
    assert site.loaded() == []
    assert done.stdout == full.stdout
    assert "show" in done.stdout
    assert "extra" not in done.stdout
    done = site.python("-m", "heinzel", "system", "info", "--json")
    assert json.loads(done.stdout)["plugin_errors"] == {
        "heinzel-org": "Skipped: another module is already named 'org'; the plugin must rename its module"
    }


@started
def test_expert_mode_offers_every_command_of_the_group(site):
    offered, loaded = _both(site, HZ_EXPERT="true", _HZ_COMPLETE="complete_zsh", _TYPER_COMPLETE_ARGS="hz system ")
    assert loaded == []
    assert "serve" in offered.stdout


@pytest.mark.parametrize("shell", ["zsh", "fish", "bash"])
@pytest.mark.parametrize(
    ("line", "words"),
    [("hz ", []), ("hz sys", []), ("hz system ", ["system"]), ("hz system plugin a", ["system", "plugin"])],
)
def test_the_words_before_the_one_to_complete(monkeypatch, shell, line, words):
    for name, value in {"_HZ_COMPLETE": f"complete_{shell}", **SHELLS[shell](line)}.items():
        monkeypatch.setenv(name, value)
    assert typed_words() == words


@pytest.mark.parametrize("asked", ["", "complete", "complete_nushell", "source_zsh", "complete_bash"])
def test_an_odd_question_of_a_shell_has_no_words(monkeypatch, asked):
    monkeypatch.setenv("_HZ_COMPLETE", asked)
    monkeypatch.setenv("_TYPER_COMPLETE_ARGS", "hz system ")
    monkeypatch.delenv("COMP_WORDS", raising=False)
    assert typed_words() == []


def test_a_typer_that_keeps_its_shells_elsewhere_costs_time_and_not_the_tab(monkeypatch):
    monkeypatch.setitem(sys.modules, "typer._click.shell_completion", None)
    monkeypatch.setenv("_HZ_COMPLETE", "complete_zsh")
    monkeypatch.setenv("_TYPER_COMPLETE_ARGS", "hz system ")
    assert typed_words() == []


def test_a_group_with_an_operation_that_lacks_a_service_is_not_known_without_the_plugins(make_kernel):
    class Lent:
        """What a switched-off module provided; a plugin may provide it instead."""

    def use(lent: Lent) -> str:
        """Use it."""
        return str(lent)

    lender, group, other = Module("lender", "Lends."), Module("group", "Uses."), Module("other", "Uses nothing.")
    lender.service(Lent)
    group.operation(use)
    settings = Settings(disabled_modules=frozenset({"lender"}))
    kernel = make_kernel(settings_=settings, lender=lender, group=Module("group", "Uses."), group__below=group)
    assert not known_alone(kernel, ["group"])
    kernel = make_kernel(settings_=settings, lender=lender, other=other)
    assert known_alone(kernel, ["other"])
    assert not known_alone(kernel, ["group"])  # not there at all: a plugin's
    assert known_alone(make_kernel(lender=lender, group=group), ["group"])


def test_plugins_load_later_only_when_the_start_says_so():
    with plugins_later():
        assert isinstance(boot(), JobKernel)
        assert not isinstance(boot(builtin_only=True), JobKernel)
    assert not isinstance(boot(), JobKernel)
