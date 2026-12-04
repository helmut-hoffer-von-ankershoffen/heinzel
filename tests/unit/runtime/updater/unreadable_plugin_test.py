"""Plugins whose repository can't be read: what is said about each case, and that only their own plugin waits."""

import subprocess

import pytest

from heinzel.kernel import CorePin
from heinzel.modules.system.plugin._probe import classify, probe_github
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import plugin_holds
from heinzel.modules.system.updater._unreadable import KeptPlugins, refusal, unreadable
from tests.unit.runtime.updater.plugin_releases_test import NEW, GitHub, Receipt, tagged_pin

pytestmark = pytest.mark.unit

URL = "https://github.com/acme-example/heinzel-example"


@pytest.mark.parametrize(
    ("said", "reason"),
    [
        ("fatal: could not read Username for 'https://github.com': terminal prompts disabled", "refused access"),
        ("remote: Write access to repository not granted. The requested URL returned error: 403", "refused access"),
        ("fatal: Authentication failed for 'https://github.com/a/b/'", "refused access"),
        ("remote: Repository not found.", "no such repository"),
        ("The requested URL returned error: 404", "no such repository"),
        ("fatal: unable to access: Could not resolve host: github.com", "network error"),
        ("fatal: unable to access: Failed to connect to github.com port 443", "network error"),
        ("fatal: something else", "git couldn't read the repository"),
    ],
)
def test_what_git_says_becomes_a_plain_reason(said, reason):
    assert reason in classify(said)


class Runner:
    def __init__(self, returncode=0, stderr="", raises=None):
        self.returncode, self.stderr, self.raises, self.commands = returncode, stderr, raises, []

    def run(self, command, *, timeout, env=None, **_):
        self.commands.append((command, env))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(command, self.returncode, "", self.stderr)


def test_the_probe_asks_github_without_ever_prompting():
    runner = Runner()
    assert probe_github(URL, runner) is None
    command, env = runner.commands[0]
    assert command == ["git", "ls-remote", "--quiet", URL, "HEAD"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert "no such repository" in probe_github(URL, Runner(128, "remote: Repository not found."))
    assert "network error" in probe_github(URL, Runner(raises=subprocess.TimeoutExpired("git", 20)))
    assert probe_github(URL, Runner(raises=FileNotFoundError("git"))) is None


def test_other_hosts_are_not_probed():
    runner = Runner(128, "boom")
    assert probe_github("https://example.test/a/b", runner) is None
    assert runner.commands == []


def git_pin(name, url=URL):
    return CorePin("ref", f"{name} @ git+{url}@main", ref="main", name=name, git=url)


def test_one_repository_is_asked_once_and_the_refusal_names_each_plugin_and_how_to_skip_it():
    asked = []
    pins = [git_pin("heinzel-one"), git_pin("heinzel-two"), git_pin("heinzel-three"), CorePin("index", "heinzel-pypi")]

    def probe(url):
        asked.append(url)
        return "it is gone"

    found = unreadable(pins, probe, frozenset({"heinzel-three"}))
    assert found == {"heinzel-one": "it is gone", "heinzel-two": "it is gone"}
    assert asked == [URL]
    said = refusal(found)
    assert "Can't read the repository of heinzel-one: it is gone." in said
    assert "Nothing was changed." in said
    assert "hz system update --skip heinzel-one --skip heinzel-two" in said
    assert "hz system keep heinzel-one && hz system keep heinzel-two" in said
    assert unreadable(pins, None) == {}


def test_a_choice_holds_only_for_the_repository_it_was_made_for(tmp_path):
    store = KeptPlugins(tmp_path)
    store.write({"heinzel-one": URL, "heinzel-pypi": URL})
    assert store.names([git_pin("heinzel-one"), CorePin("index", "heinzel-pypi")]) == {"heinzel-one"}
    assert store.names([git_pin("heinzel-one", URL + "-fork")]) == frozenset()
    (tmp_path / "kept-plugins.json").write_text("not json")
    assert store.read() == {}
    assert KeptPlugins(None).read() == {}


def test_one_repository_that_cant_be_read_holds_its_own_plugin_only():
    class Private(GitHub):
        def __call__(self, path):
            if "heinzel-maps" in path:
                msg = "HTTP 403"
                raise OSError(msg)
            return super().__call__(path)

    github = Private({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]})
    releases = PyPIPluginReleases(
        Receipt([tagged_pin("heinzel-maps"), tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"}),
        github=github,
    )
    newer, followed = releases._scan(5.0)
    assert list(newer) == ["heinzel-weather"]
    assert followed == ["heinzel-weather"]
    assert releases._unread == [
        "heinzel-maps waits: its repository can't be read. `hz system keep heinzel-maps` keeps it as installed."
    ]


def test_a_kept_plugin_is_never_asked_about_and_is_listed_as_held():
    def github(path):
        raise AssertionError(path)

    releases = PyPIPluginReleases(
        Receipt([tagged_pin("heinzel-maps")], {"heinzel-maps": "0.2.0"}),
        github=github,
        kept=lambda _pins: frozenset({"heinzel-maps"}),
    )
    assert releases.newer(5.0) == {}
    assert releases.pinned(5.0).newer == {}
    assert releases.tag_commit("heinzel-maps", "0.3.0", 5.0) is None
    holds = plugin_holds([tagged_pin("heinzel-maps")], set(), {"heinzel-maps"})
    assert [(h.name, h.why) for h in holds] == [("heinzel-maps", "kept")]
