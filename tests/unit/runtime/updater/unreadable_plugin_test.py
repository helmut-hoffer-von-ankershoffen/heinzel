"""Plugins whose repository can't be read: what is said about each case, and that only their own plugin waits."""

import json
import subprocess
import zipfile
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.kernel import CorePin
from heinzel.modules.system.plugin._change_guards import _keep_hint
from heinzel.modules.system.plugin._probe import SIGN_IN_UNREADABLE, classify, probe_github
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import plugin_holds
from heinzel.modules.system.updater._unreadable import KeptPlugins, once_marker, refusal, tidy, unreadable
from heinzel.modules.system.updater._update import UpdateService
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
    assert "Nothing was updated." in said
    assert "hz system update --skip heinzel-one --skip heinzel-two" in said
    assert "hz system keep heinzel-one && hz system keep heinzel-two" in said
    assert unreadable(pins, None) == {}


def test_a_network_failure_never_advises_keeping():
    said = refusal({"heinzel-one": "GitHub couldn't be reached (network error)"})
    assert "--skip heinzel-one" in said
    assert "hz system keep" not in said
    assert "try again once the network is back" in said


def kept_copy(tmp_path, name, *, once, record=True):
    wheel = tmp_path / "kept-wheels" / name / "0" / f"{name}-1.0-py3-none-any.whl"
    wheel.parent.mkdir(parents=True)
    with zipfile.ZipFile(wheel, "w") as archive:
        if record:
            source = {"entry": {"name": name, "git": URL}, "pin": asdict(git_pin(name))}
            archive.writestr(f"{name}-1.0.dist-info/heinzel_source.json", json.dumps(source))
    if once:
        once_marker(wheel).touch()
    return CorePin("local", f"{name} @ {wheel.as_uri()}", ref=str(wheel), name=name)


def test_the_receipt_naming_a_kept_wheel_is_the_whole_record(tmp_path):
    one = kept_copy(tmp_path, "heinzel-one", once=False)
    two = kept_copy(tmp_path, "heinzel-two", once=True)
    unrecorded = kept_copy(tmp_path, "heinzel-three", once=False, record=False)
    store = KeptPlugins(SimpleNamespace(prefix=tmp_path / "tool"))
    pins = [one, two, unrecorded]
    assert list(store.active(pins)) == ["heinzel-one", "heinzel-two", "heinzel-three"]  # never taken for removable
    assert store.names(pins) == {"heinzel-one", "heinzel-three"}  # a skip is held, not kept
    assert store.original(pins) == [git_pin("heinzel-one"), git_pin("heinzel-two"), unrecorded]
    again = [git_pin("heinzel-one"), two]  # removed and added again from git: the choice is gone
    assert list(store.active(again)) == ["heinzel-two"]
    tidy(tmp_path, again, lambda name: name != "heinzel-three")
    assert not Path(one.ref).exists()
    assert Path(two.ref).exists()
    assert Path(unrecorded.ref).exists()  # its plugin isn't installed: maybe the only copy
    assert once_marker(Path(two.ref)).exists()


def test_one_repository_that_cant_be_read_holds_its_own_plugin_only():
    class Private(GitHub):
        def __call__(self, path):
            if "heinzel-maps" in path:
                msg = "HTTP 404"
                raise LookupError(msg)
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


def test_an_unreachable_github_fails_the_look_so_the_news_already_found_stays():
    def github(path):
        raise OSError(path)

    releases = PyPIPluginReleases(Receipt([tagged_pin("heinzel-maps")], {"heinzel-maps": "0.2.0"}), github=github)
    with pytest.raises(OSError, match="heinzel-maps"):
        releases.newer(5.0)


def test_a_held_plugin_is_never_asked_about_and_is_listed_as_held():
    def github(path):
        raise AssertionError(path)

    pin = CorePin("local", "heinzel-maps @ file:///kept.whl", ref="/kept.whl", name="heinzel-maps")
    releases = PyPIPluginReleases(Receipt([pin], {"heinzel-maps": "0.2.0"}), github=github)
    assert releases.newer(5.0) == {}
    assert releases.pinned(5.0).newer == {}
    holds = plugin_holds([tagged_pin("heinzel-maps")], set(), {"heinzel-maps"})
    assert [(h.name, h.why) for h in holds] == [("heinzel-maps", "kept")]


def test_nothing_is_asked_when_nothing_is_reinstalled():
    def required(_plugins):
        raise AssertionError

    result = object()
    core = CorePin("release", "heinzel", ref="v1.0.0")
    pinned = CorePin("commit", f"heinzel-one @ git+{URL}@{'a' * 40}", ref="a" * 40, name="heinzel-one", git=URL)
    service = SimpleNamespace(require_readable=required)
    assert UpdateService._with_plugins(service, result, core, [pinned], None) is result


def test_the_probe_keeps_home_and_path_for_git(monkeypatch):
    monkeypatch.setenv("HOME", "/fixture/home")
    monkeypatch.setenv("PATH", "/fixture/bin")
    monkeypatch.setenv("HZ_CREDENTIAL_TOKEN", "secret")
    monkeypatch.setenv("GIT_ASKPASS", "/fixture/askpass")
    monkeypatch.setenv("SSH_ASKPASS", "/fixture/ssh-askpass")
    runner = Runner()
    assert probe_github(URL, runner) is None
    env = runner.commands[0][1]
    assert env["HOME"] == "/fixture/home"
    assert env["PATH"] == "/fixture/bin"
    assert "HZ_CREDENTIAL_TOKEN" not in env
    assert env["GIT_ASKPASS"] == ""
    assert env["SSH_ASKPASS"] == ""
    assert env["GIT_TERMINAL_PROMPT"] == "0"


NO_SIGN_IN = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
CLOSED = f"failed to get: -25308\n{NO_SIGN_IN}"
CLOSED_MANAGER = f"fatal: Interaction with the Security Server is not allowed. [0xffff9d24]\n{NO_SIGN_IN}"


class Session(Runner):
    """git fails with `stderr`; launchctl names the session, or can't."""

    def __init__(self, stderr, session="Background", code=0):
        super().__init__(128, stderr)
        self.session, self.code = session, code

    def run(self, command, *, timeout, env=None, **_):
        if command[0] == "/bin/launchctl":
            return subprocess.CompletedProcess(command, self.code, f"{self.session}\n", "")
        return super().run(command, timeout=timeout, env=env)


@pytest.mark.parametrize(("said", "session"), [(NO_SIGN_IN, "Background"), (CLOSED, "Aqua"), (CLOSED_MANAGER, "Aqua")])
def test_a_sign_in_this_session_cant_read_is_not_called_a_refusal(said, session):
    reason = probe_github(URL, Session(said, session), "darwin")
    assert reason == ("this session can't read the GitHub sign-in; run this in the hz app or in a terminal on that Mac")


@pytest.mark.parametrize(
    ("runner", "platform"),
    [
        (Session(NO_SIGN_IN, "Aqua"), "darwin"),  # the desktop session, never signed in
        (Session(NO_SIGN_IN, "", 0), "darwin"),
        (Session(NO_SIGN_IN, "Background", 1), "darwin"),
        (Session(NO_SIGN_IN), "linux"),
        (Session("fatal: Authentication failed for 'https://github.com/a/b/'"), "darwin"),  # read, then refused
        (Session("remote: Permission denied. 403"), "darwin"),
    ],
)
def test_a_real_refusal_keeps_its_words(runner, platform):
    assert "GitHub refused access" in probe_github(URL, runner, platform)


def test_an_unreadable_sign_in_never_advises_keeping_or_waiting_for_the_network():
    said = refusal({"heinzel-one": SIGN_IN_UNREADABLE})
    assert f"Can't read the repository of heinzel-one: {SIGN_IN_UNREADABLE}." in said
    assert "Nothing was updated." in said
    assert "hz system keep" not in said
    assert "network" not in said
    assert "then Skip" not in said


def test_a_failed_uv_run_beside_an_unreadable_sign_in_advises_no_keeping():
    pin = git_pin("heinzel-one")
    installation = SimpleNamespace(plugin_pins=lambda: [pin])
    command = ["uv", "tool", "install", pin.requirement]
    hint = _keep_hint(installation, lambda _url: SIGN_IN_UNREADABLE, command)
    assert hint == f"Can't read the repository of heinzel-one: {SIGN_IN_UNREADABLE}."
