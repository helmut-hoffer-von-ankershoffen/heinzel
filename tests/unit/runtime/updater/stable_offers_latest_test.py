"""By hand Stable takes GitHub's Latest, never a newer final whose tests still run or failed, and names that one.

A final release is public before its tests ran and becomes Latest once they accepted it (ADR 0114, 0209). Every test
asks a made-up release server on 127.0.0.1. The case that led here: Stable has 0.9.98, 0.9.99 was refused, and
`hz system update` installed it.
"""

from urllib.error import URLError
from urllib.request import HTTPSHandler

import pytest

from heinzel import HeinzelError
from heinzel.kernel import ReleaseCache
from heinzel.modules import system
from heinzel.modules.system._service import DEFAULT_REPOSITORY, GitHubReleases
from heinzel.modules.system.updater import _update_channels
from heinzel.modules.system.updater._update import UpdateService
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


class NewestUv(FakeUv):
    """uv as the package index leads it: without an exact version it takes the newest one there, 0.9.99."""

    def __call__(self, command, environment=None):
        if command[1:3] == ["tool", "install"]:
            self.next_version = None if "@v" in command[command.index("--python") + 2] else "0.9.99"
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
        uv = NewestUv(version)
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


def test_with_the_pins_kept_a_plugin_that_forbids_latest_stays_and_so_does_hz(hz, final):
    final(verdict=False)
    service = hz("0.9.97")
    service.uv.failures = [BLOCKED]
    _plan, result = by_hand(service, "0.9.97", keep_pins=True)
    assert [line for line in service.uv.constraint_contents if "heinzel==" in line] == [
        "heinzel==0.9.98\n",
        "heinzel==0.9.97\n",
    ]
    assert (service.uv.version, service.uv.plugins) == ("0.9.97", {"heinzel-acme": "1.0.0"})
    assert "newest stable release is 0.9.98" in result.message
    receipt = service._installation.prefix / "uv-receipt.toml"
    assert "constraints" not in receipt.read_text(encoding="utf-8")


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
