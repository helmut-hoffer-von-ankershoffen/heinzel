"""By hand Stable takes GitHub's Latest, never a newer final whose tests still run or failed, and names that one.

A final release is public before its tests ran and becomes Latest once they accepted it (ADR 0114, 0209). Every test
asks a made-up release server on 127.0.0.1. The case that led here: Stable has 0.9.98, 0.9.99 was refused, and
`hz system update` installed it.
"""

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import HTTPSHandler

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from heinzel import HeinzelError
from heinzel.kernel import ReleaseCache
from heinzel.modules import system
from heinzel.modules.system._service import DEFAULT_REPOSITORY, GitHubReleases
from heinzel.modules.system.updater import _update_channels
from heinzel.modules.system.updater._update import UpdateService
from heinzel.modules.system.updater._update_agreed import within
from tests.fixtures.release_server import Release, ReleaseServer
from tests.unit.runtime.updater.dev_offers_what_passed_test import wheel
from tests.unit.runtime.updater.system_update_test import (
    BLOCKED,
    REPO,
    FakeUv,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    installation,
    isolated_python,  # noqa: F401 - the same
)

pytestmark = pytest.mark.unit
LATEST_PAGE = f"/{DEFAULT_REPOSITORY}/releases/latest"
SAID = {
    None: "0.9.99 is still being tested, it can come in about half an hour.",
    False: "0.9.99 did not pass its tests, so it is left out.",
}
NOT_YET = pytest.mark.parametrize("verdict", SAID, ids=["still being tested", "failed"])
INSTALLED_FROM = {
    "the package index": "",
    "a release tag": f'git = "{REPO}?rev=v0.9.97"',
    "its own wheel, from Dev": f'url = "{wheel("0.9.97")}"',
}
EACH_WAY = pytest.mark.parametrize("core", INSTALLED_FROM.values(), ids=INSTALLED_FROM)


class SolvingUv(FakeUv):
    """uv as the package index leads it: the newest hz there that the requirement, the constraints and the plugin allow.

    Without one it finds no solution and names the plugin.
    """

    needs = ""
    """Which hz the plugin allows, e.g. `<0.9.98`."""

    def __call__(self, command, environment=None):
        if command[1:3] != ["tool", "install"]:
            return super().__call__(command, environment)
        core = Requirement(command[command.index("--python") + 2])
        limits = [str(core.specifier), self.needs if any("heinzel-acme" in part for part in command) else ""]
        if "--constraints" in command:
            lines = Path(command[command.index("--constraints") + 1]).read_text(encoding="utf-8").splitlines()
            limits += [str(item.specifier) for item in map(Requirement, lines) if item.name == "heinzel"]
        if "--upgrade-package" in command:
            limits.append(str(Requirement(command[command.index("--upgrade-package") + 1]).specifier))
        if core.url is None:
            allowed = SpecifierSet(",".join(filter(None, limits)))
            found = [version for version in ("0.9.97", "0.9.98", "0.9.99") if version in allowed]
            self.next_version = found[-1] if found else None
            if not found:
                self.failures = [BLOCKED, *self.failures]
        return super().__call__(command, environment)


@pytest.fixture
def server(monkeypatch):
    """0.9.98 is Latest; `final(verdict=...)` publishes 0.9.99 beside it."""
    known = ReleaseServer(Release("0.9.97", 9 * 24 * 60), Release("0.9.98", 5 * 24 * 60))
    known.latest = "0.9.98"
    monkeypatch.setattr(_update_channels, "_today", {})
    with known.running() as running:
        running.takes_over(monkeypatch)
        yield running


@pytest.fixture
def final(server):
    return lambda *, verdict: server.publish(Release("0.9.99", 5, verdict=verdict))


@pytest.fixture
def hz(server, tmp_path):
    """`hz(version, core)`: the updater of an installation on Stable, down to what it tells uv."""

    def made(version="0.9.98", core="", follows="stable"):
        uv = SolvingUv(version)
        target = installation(tmp_path, core, uv)
        target.installed_versions = lambda _names: {"heinzel-acme": "1.0.0"}
        service = UpdateService(target, GitHubReleases(DEFAULT_REPOSITORY, follows, tmp_path / "cache"))
        service.uv = uv
        return service

    return made


def by_hand(service, current, *, keep_pins=False):
    """`hz system update`: the plan, and the update that carries it out."""
    plan = service.plan(current=current)
    return plan, service.update(current=current, agreed=None if keep_pins else plan, shown=plan)


# --- never a newer final whose tests still run or failed --------------------------------------------------------------


@NOT_YET
@EACH_WAY
def test_an_older_hz_gets_latest_and_never_the_newer_one(hz, final, core, verdict):
    final(verdict=verdict)
    service = hz("0.9.97", core)
    plan, result = by_hand(service, "0.9.97")
    assert (plan.latest, plan.target, plan.left_out) == ("0.9.98", "0.9.98", SAID[verdict])
    assert (service.uv.version, result.after, result.latest) == ("0.9.98", "0.9.98", "0.9.98")
    assert result.left_out == SAID[verdict]
    assert SAID[verdict] in system.render_update(result).plain.splitlines()  # what the terminal shows


@NOT_YET
def test_with_latest_installed_nothing_is_offered_and_the_reason_is_named(hz, final, verdict):
    final(verdict=verdict)
    service = hz()
    plan, result = by_hand(service, "0.9.98")
    assert plan.target is None
    assert plan.core == "hz 0.9.98 stays: it is the newest release on stable that passed its tests."
    assert (plan.left_out, result.left_out) == (SAID[verdict], SAID[verdict])
    assert (service.uv.version, result.after, result.updated) == ("0.9.98", "0.9.98", False)


@NOT_YET
def test_nor_with_the_pins_kept(hz, final, verdict):
    final(verdict=verdict)
    service = hz("0.9.97")
    _plan, result = by_hand(service, "0.9.97", keep_pins=True)
    assert (service.uv.version, result.after) == ("0.9.98", "0.9.98")


@pytest.mark.parametrize("asked", ["", ">=0.9.90", "<1,>=0.9.90", "==0.9.*"])
def test_with_the_pins_kept_a_plugin_that_forbids_latest_stays_and_so_does_hz(hz, final, asked):
    """Whatever the installation asks the index for: on the way back from Dev hz itself writes `>=`."""
    final(verdict=False)
    service = hz("0.9.97", f'specifier = "{asked}"' if asked else "")
    service.uv.needs = "<0.9.98"
    _plan, result = by_hand(service, "0.9.97", keep_pins=True)
    held = [line.strip() for line in service.uv.constraint_contents if "heinzel==" in line]
    assert (set(held[:-1]), held[-1]) == ({"heinzel==0.9.98"}, "heinzel==0.9.97")
    assert len(held) > 2
    assert (service.uv.version, service.uv.plugins) == ("0.9.97", {"heinzel-acme": "1.0.0"})
    assert "newest stable release is 0.9.98" in result.message
    receipt = service._installation.prefix / "uv-receipt.toml"
    assert "constraints" not in receipt.read_text(encoding="utf-8")


def test_with_the_pins_kept_a_plugin_no_hz_suits_still_steps_down(hz, final):
    """hz gives way once; after that the plugin's own steps decide, as before."""
    final(verdict=False)
    service = hz("0.9.97")
    service.uv.needs = "<0.9"
    _plan, result = by_hand(service, "0.9.97", keep_pins=True)
    assert (service.uv.version, service.uv.plugins, result.after) == ("0.9.97", {}, "0.9.97")


@pytest.mark.parametrize("limit", ["<0.9.98", "!=0.9.98", "==0.9.97"])
def test_with_the_pins_kept_a_constraint_without_latest_keeps_hz_and_stays(hz, final, limit):
    final(verdict=False)
    service = hz("0.9.97")
    receipt = service._installation.prefix / "uv-receipt.toml"
    kept = f'constraints = [{{ name = "heinzel", specifier = "{limit}" }}]'
    receipt.write_text(
        receipt.read_text(encoding="utf-8").replace("[tool]\n", f"[tool]\n{kept}\n", 1), encoding="utf-8"
    )
    _plan, result = by_hand(service, "0.9.97", keep_pins=True)
    assert (service.uv.version, service.uv.plugins) == ("0.9.97", {"heinzel-acme": "1.0.0"}), result.message
    assert "newest stable release is 0.9.98" in result.message
    assert tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"]["constraints"] == [
        {"name": "heinzel", "specifier": limit}
    ]


def test_an_update_that_is_killed_leaves_a_note_of_both_versions_it_may_hold(hz):
    """The next install takes exactly these out of the receipt again."""
    noted = []
    scope = SimpleNamespace(record_added=lambda constraints, _options: noted.extend(constraints))
    with hz("0.9.97")._held({"heinzel": "0.9.98"}, scope, {"heinzel": "0.9.97"}):
        assert [json.loads(entry)["specifier"] for entry in noted] == ["==0.9.98", "==0.9.97"]


def test_beside_a_constraint_that_names_a_file_nothing_is_held():
    held = {"heinzel": "0.9.98"}
    assert within(["heinzel @ file:///opt/heinzel-0.9.97-py3-none-any.whl"], held, "0.9.97") == {}
    assert within(["heinzel-acme<2", "heinzel>=0.9.90"], held, "0.9.97") == held


def test_without_the_pins_kept_such_a_constraint_still_stops_the_update(hz, final):
    """The plan promised Latest; the installation's own rule forbids it, so nothing changes and the person is told."""
    final(verdict=False)
    service = hz("0.9.97")
    receipt = service._installation.prefix / "uv-receipt.toml"
    limit = 'constraints = [{ name = "heinzel", specifier = "!=0.9.98" }]'
    receipt.write_text(
        receipt.read_text(encoding="utf-8").replace("[tool]\n", f"[tool]\n{limit}\n", 1), encoding="utf-8"
    )
    with pytest.raises(HeinzelError):
        by_hand(service, "0.9.97")
    assert (service.uv.version, service.uv.plugins) == ("0.9.97", {"heinzel-acme": "1.0.0"})


def test_every_constraint_on_hz_counts():
    assert within(["heinzel>=0.9.90", "heinzel!=0.9.98"], {"heinzel": "0.9.98"}, "0.9.97") == {"heinzel": "0.9.97"}


@pytest.mark.parametrize("keep_pins", [False, True], ids=["pins move", "pins kept"])
@pytest.mark.parametrize(
    ("asked", "ends"),
    [("!=0.9.98", "0.9.97"), ("<1,>=0.9.90", "0.9.98"), ("==0.9.*", "0.9.98"), ("~=0.9.90", "0.9.98")],
)
def test_a_range_a_person_asked_the_index_for_lets_no_newer_one_in(hz, final, asked, ends, keep_pins):
    final(verdict=False)
    service = hz("0.9.97", f'specifier = "{asked}"')
    _plan, result = by_hand(service, "0.9.97", keep_pins=keep_pins)
    assert (service.uv.version, result.after, result.updated) == (ends, ends, ends != "0.9.97")
    assert result.latest == "0.9.98"


@NOT_YET
def test_who_follows_dev_and_asks_for_stable_gets_latest(hz, server, final, verdict):
    final(verdict=verdict)
    server.publish(Release("0.9.100rc1", 200))
    plan = hz("0.9.97", follows="dev").plan(current="0.9.97", channel="stable")
    assert (plan.target, plan.left_out) == ("0.9.98", SAID[verdict])


@NOT_YET
def test_on_the_way_back_from_dev_it_is_not_taken_either(hz, final, verdict):
    final(verdict=verdict)
    service = hz("0.9.98rc4", INSTALLED_FROM["its own wheel, from Dev"])
    _plan, result = by_hand(service, "0.9.98rc4")
    assert (service.uv.version, result.after) == ("0.9.98", "0.9.98")
    assert "heinzel==0.9.98\n" in service.uv.constraint_contents


def test_on_the_way_back_a_plugin_that_forbids_latest_goes_out_also_with_the_pins_kept(hz, final):
    """The index does not have the candidate hz comes from, so staying is no way out there."""
    final(verdict=False)
    service = hz("0.9.98rc4", INSTALLED_FROM["its own wheel, from Dev"])
    service.uv.needs = "<0.9.98"
    _plan, result = by_hand(service, "0.9.98rc4", keep_pins=True)
    assert (service.uv.version, service.uv.plugins, result.after) == ("0.9.98", {}, "0.9.98")


# --- what a person reads ----------------------------------------------------------------------------------------------


@NOT_YET
def test_the_channel_names_it_and_the_hints_do_not(hz, final, tmp_path, verdict):
    final(verdict=verdict)
    service = hz("0.9.97")
    assert service.channel_summary("stable", "0.9.97").splitlines()[-1] == SAID[verdict]
    assert service.left_out("stable", "0.9.97") == SAID[verdict]
    assert "moves hz 0.9.97 to stable 0.9.98" in service.channel_statement("dev", "stable", "0.9.97")
    assert ReleaseCache(tmp_path / "cache").newer_than("0.9.98", "stable") is None


def test_who_has_the_refused_one_already_keeps_it_and_is_told(hz, final):
    final(verdict=False)
    service = hz("0.9.99")
    plan, result = by_hand(service, "0.9.99")
    told = "hz 0.9.99, which you have, did not pass its tests; the next one that passes replaces it."
    assert (plan.target, plan.left_out, result.left_out) == (None, told, told)
    assert (service.uv.version, result.after) == ("0.9.99", "0.9.99")


def test_an_early_build_is_never_named_on_stable(hz, server):
    server.publish(Release("0.9.99rc75", 100, verdict=False), Release("0.9.100", 50, verdict=False, flagged=True))
    plan = hz().plan(current="0.9.98")
    assert (plan.target, plan.left_out) == (None, None)
    assert plan.core == "hz 0.9.98 stays: it is the newest release on stable."


# --- it comes once it is Latest ---------------------------------------------------------------------------------------


@EACH_WAY
def test_it_comes_as_soon_as_it_is_latest(hz, server, final, core):
    final(verdict=True)
    server.latest = "0.9.99"
    service = hz("0.9.97", core)
    plan, result = by_hand(service, "0.9.97")
    assert (plan.target, plan.left_out) == ("0.9.99", None)
    assert (service.uv.version, result.after, result.left_out) == ("0.9.99", "0.9.99", None)


def test_accepted_but_not_latest_yet_it_waits_without_a_word(hz, final):
    final(verdict=True)
    service = hz()
    plan, result = by_hand(service, "0.9.98")
    assert (plan.target, plan.left_out, result.left_out, service.uv.version) == (None, None, None, "0.9.98")


# --- no answer is no update -------------------------------------------------------------------------------------------


def silent(server, monkeypatch, *, limited):
    """github.com doesn't say which release is Latest, and the REST API has no answer either."""
    server.rate_limited = limited
    there = server.https_open

    def lost(handler, asked):
        if asked.selector == LATEST_PAGE or (not limited and asked.host == "api.github.com"):
            raise URLError(OSError("away"))
        return there(handler, asked)

    monkeypatch.setattr(HTTPSHandler, "https_open", lost)


@pytest.mark.parametrize("limited", [True, False], ids=["the request limit is used up", "GitHub is away"])
def test_when_nobody_says_which_one_is_latest_an_index_installation_stays(hz, server, final, limited, monkeypatch):
    final(verdict=True)
    silent(server, monkeypatch, limited=limited)
    service = hz("0.9.97")
    plan, result = by_hand(service, "0.9.97")
    assert (plan.target, plan.latest) == (None, None)
    assert (service.uv.version, result.after) == ("0.9.97", "0.9.97")
    first = result.message.splitlines()[0]
    assert first.startswith("hz 0.9.97 stays installed. The newest stable release could not be checked")
    again = "Run `hz system update` again then." if limited else "hz asks again with the next `hz system update`"
    assert again in result.message


@pytest.mark.parametrize("limited", [True, False], ids=["the request limit is used up", "GitHub is away"])
@pytest.mark.parametrize("way", list(INSTALLED_FROM)[1:])
def test_when_nobody_says_which_one_is_latest_any_other_stays_and_says_when(hz, server, way, limited, monkeypatch):
    server.publish(Release("0.9.99", 5))
    silent(server, monkeypatch, limited=limited)
    core = INSTALLED_FROM[way]
    service = hz("0.9.97", core)
    plan = service.plan(current="0.9.97")
    again = "Run `hz system update` again then." if limited else "hz asks again with the next `hz system update`"
    with pytest.raises(HeinzelError, match=again):
        service.update(current="0.9.97", agreed=plan)
    assert (service.uv.commands, service.uv.version) == ([], "0.9.97")


@pytest.mark.parametrize("lost", ["pypi.org", "acceptance.json"])
def test_what_cannot_be_named_never_stops_the_update(hz, server, final, lost):
    final(verdict=False)
    answer = server.answer
    server.answer = lambda host, path: (503, {}, b"") if lost in f"{host}{path}" else answer(host, path)
    service = hz("0.9.97")
    plan, result = by_hand(service, "0.9.97")
    assert (plan.target, plan.left_out) == ("0.9.98", None)
    assert (service.uv.version, result.after) == ("0.9.98", "0.9.98")


def test_not_even_an_unknown_error_while_naming_stops_the_update(hz, monkeypatch):
    def broken(*_asked):
        raise RuntimeError

    monkeypatch.setattr(_update_channels, "beside", broken)
    service = hz("0.9.97")
    plan, result = by_hand(service, "0.9.97")
    assert (plan.left_out, result.after) == (None, "0.9.98")


@pytest.mark.parametrize("look", ["the plan", "the channel"])
def test_after_a_look_without_an_answer_nothing_of_an_earlier_one_is_said(hz, server, look, monkeypatch):
    """A web server runs for days: "still being tested" must not stand beside "could not be asked"."""
    server.publish(Release("0.9.99", 5, verdict=None))
    service = hz()
    ask = service.plan if look == "the plan" else lambda *, current: service.channel_summary("stable", current)
    ask(current="0.9.98")
    assert service.left_out("stable", "0.9.98") == SAID[None]
    silent(server, monkeypatch, limited=False)
    ask(current="0.9.98")
    assert service.left_out("stable", "0.9.98") is None


def test_what_was_left_out_is_said_only_while_the_look_is_new(hz, server, monkeypatch):
    server.publish(Release("0.9.99", 5, verdict=None))
    service = hz()
    began = service._clock()
    service.plan(current="0.9.98")
    assert service.left_out("stable", "0.9.98") == SAID[None]
    monkeypatch.setattr(service, "_clock", lambda: began + _update_channels.TODAY_SECONDS + 60)
    assert service.left_out("stable", "0.9.98") is None


def test_a_slow_install_still_names_what_the_plan_left_out(hz, final, monkeypatch):
    final(verdict=False)
    service = hz("0.9.97")
    began, run = service._clock(), service.uv.__call__

    def slow(command, environment=None):
        monkeypatch.setattr(service, "_clock", lambda: began + _update_channels.TODAY_SECONDS + 60)
        return run(command, environment)

    monkeypatch.setattr(service._installation, "_runner", slow)
    _plan, result = by_hand(service, "0.9.97")
    assert (result.after, result.left_out) == ("0.9.98", SAID[False])
