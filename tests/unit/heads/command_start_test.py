"""A command of Core starts without the plugins and loads them when it asks for what they may change (ADR 0169)."""

import pytest

from heinzel.heads.cli._mount import command_at, looks_like_core, only_reads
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
FULL = """
import sys
from heinzel.heads import cli
from heinzel.heads.cli import _mount
_mount.looks_like_core = lambda arguments: False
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


def test_a_shell_that_completes_a_word_sees_every_plugin(monkeypatch):
    monkeypatch.setenv("_HZ_COMPLETE", "complete_zsh")
    assert not looks_like_core(["system", "info"])


def test_plugins_load_later_only_when_the_start_says_so():
    with plugins_later():
        assert isinstance(boot(), JobKernel)
        assert not isinstance(boot(builtin_only=True), JobKernel)
    assert not isinstance(boot(), JobKernel)
