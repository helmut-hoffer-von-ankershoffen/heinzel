"""A look a person asks for never answers from what `gh` kept on disk for the scheduled looks (bead lvl07).

`gh api --cache 10m` shares its answers between all processes of a person: on 25 December 2026 `hz system update` said
"already newest (0.3.75)" seven minutes after 0.3.76 was out, because the web server had asked just before.
"""

import json
import subprocess
from types import SimpleNamespace

import pytest

from heinzel.modules.system import _gh_kept
from heinzel.modules.system.plugin import _sources
from heinzel.modules.system.updater import _github_kept
from heinzel.modules.system.updater._plugin_releases import plugin_releases
from heinzel.modules.system.updater._update import UpdateService
from tests.unit.runtime.updater.plugin_releases_test import API, NEW, OLD, REPO, GitHub, Receipt, tagged_pin, weather
from tests.unit.runtime.updater.system_update_all_test import tool
from tests.unit.runtime.updater.system_update_test import (
    FakeReleases,
    FakeUv,
    isolated_python,  # noqa: F401 - the autouse fixture that isolates the fake interpreter
)

pytestmark = pytest.mark.unit
NAME = "heinzel-weather"
BEFORE, AFTER = [("0.4.0", OLD)], [("0.4.0", OLD), ("0.4.1", NEW[NAME])]
SECONDS = {"m": 60, "s": 1}


class Gh:
    """`gh api` as measured with 2.107: `--cache` takes an answer on disk up to that old, else asks and keeps it."""

    def __init__(self):
        self.now, self.disk, self.github = 1000.0, {}, GitHub({NAME: BEFORE})

    def monotonic(self):
        return self.now

    def run(self, command, **_kwargs):
        path, kept = command[-1], command[command.index("--cache") + 1]
        at, answer = self.disk.get(path, (float("-inf"), None))
        if self.now - at > float(kept[:-1]) * SECONDS[kept[-1]]:
            try:
                answer = self.github(path)
            except LookupError:
                return subprocess.CompletedProcess(command, 1, "", "gh: Not Found (HTTP 404)")
            self.disk[path] = (self.now, answer)
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")


@pytest.fixture
def gh(monkeypatch):
    found = Gh()
    monkeypatch.setattr(_sources.shutil, "which", lambda name: "/opt/bin/gh")
    monkeypatch.setattr(_sources.subprocess, "run", found.run)
    monkeypatch.setattr(_gh_kept, "SYSTEM_CLOCK", found)
    monkeypatch.setattr(_gh_kept, "_person_asked_at", [float("-inf")])
    return found


def releases():
    """The plugin releases as the web server and the command line get them."""
    receipt = Receipt([tagged_pin(NAME)], {NAME: "0.4.0"})
    return plugin_releases(receipt, SimpleNamespace(provides=lambda _port: False))


def scheduled_look(gh, at: float) -> dict[str, str]:
    gh.now = at
    return releases().newer(5.0)


def test_an_update_by_hand_finds_a_release_that_came_out_after_the_last_scheduled_look(gh, tmp_path):
    assert scheduled_look(gh, 1000.0) == {}
    gh.github = GitHub({NAME: AFTER}, weather())
    assert scheduled_look(gh, 1420.0) == {}  # a scheduled look may answer from the ten minutes
    found = releases()
    pin = f'{{ name = "{NAME}", git = "{REPO}?subdirectory=plugins%2F{NAME}&rev={OLD}" }}'
    uv = FakeUv("0.2.0")
    uv.plugins = {NAME: "0.4.0"}
    service = UpdateService(tool(tmp_path, pin, uv), FakeReleases("0.2.0"), pinned=found.pinned, newer=found.newer)
    [plan] = service.plan(current="0.2.0").plugins
    assert (plan.action, plan.target) == ("update", "0.4.1")


def test_no_scheduled_look_goes_back_to_what_was_kept_before_a_person_asked(gh):
    scheduled_look(gh, 1000.0)
    gh.github = GitHub({NAME: AFTER}, weather())
    gh.now = 1420.0
    _github_kept.ask_again()  # Check now in the app, or `hz system update` in this process
    assert releases().newer(5.0) == {NAME: "0.4.1"}
    assert scheduled_look(gh, 1479.6) == {NAME: "0.4.1"}
    assert gh.github.asked.count(f"{API}/git/matching-refs/tags/{NAME}/v") == 1  # and it asks nothing again


def test_scheduled_looks_ask_github_once_in_ten_minutes(gh):
    for minute in range(10):
        scheduled_look(gh, 1000.0 + 60 * minute)
    assert gh.github.asked.count(f"{API}/git/matching-refs/tags/{NAME}/v") == 1
