"""A final release is out before its tests ran; Dev and Beta wait for them, as they do for a candidate (ADR 0209).

It is published without GitHub's pre-release flag and not as Latest (`.github/workflows/publish.yml`), and becomes
Latest once its tests accepted it (`scripts/release_chain.py`, `promote`). 0.9.94 stood like that for hours, and one
that failed stands like that for good.
"""

import pytest

from heinzel.kernel import ReleaseCache
from heinzel.modules.system._service import DEFAULT_REPOSITORY
from tests.fixtures.release_server import Release
from tests.unit.runtime.updater.dev_offers_what_passed_test import (
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    hz,  # noqa: F401 - the same
    isolated_python,  # noqa: F401 - the same
    looked,
    server,  # noqa: F401 - the same
    taken,
)

pytestmark = pytest.mark.unit
LATEST = f"github.com/{DEFAULT_REPOSITORY}/releases/latest"
SAID = {
    None: "0.9.99 is still being tested, it can come in about half an hour.",
    False: "0.9.99 did not pass its tests, so it is left out.",
}
NOT_YET = pytest.mark.parametrize("verdict", SAID, ids=["still being tested", "failed"])


@pytest.fixture
def final(server):  # noqa: F811
    """`final(verdict=...)`: 0.9.99 is public without the flag, while 0.9.98 is still Latest."""
    server.latest = "0.9.98"
    return lambda *, verdict: server.publish(Release("0.9.99", 5, verdict=verdict))


@NOT_YET
@pytest.mark.parametrize(("channel", "have"), [("dev", "0.9.99rc74"), ("beta", "0.9.98")])
def test_it_is_neither_offered_nor_installed_and_hz_says_why(hz, final, channel, have, verdict):  # noqa: F811
    final(verdict=verdict)
    service = hz(have, channel)
    plan = service.plan(current=have, channel=channel)
    result = service.update(current=have, channel=channel)
    assert (plan.target, service.installed) == (None, [])
    assert (plan.left_out, result.left_out) == (SAID[verdict], SAID[verdict])


@NOT_YET
def test_nor_while_githubs_limit_is_used_up(hz, server, final, verdict):  # noqa: F811
    final(verdict=verdict)
    server.rate_limited = True
    service = hz("0.9.99rc74")
    assert service.plan(current="0.9.99rc74", channel="dev").target is None
    assert not service.update(current="0.9.99rc74", channel="dev").updated
    assert service.installed == []


@NOT_YET
def test_the_hints_do_not_name_it(hz, final, verdict):  # noqa: F811
    final(verdict=verdict)
    service = hz("0.9.99rc74")
    service.channel_today("dev")
    assert ReleaseCache(service._releases.cache_dir).newer_than("0.9.99rc74", "dev") is None


@NOT_YET
def test_by_its_number_it_needs_a_yes(hz, final, verdict):  # noqa: F811
    final(verdict=verdict)
    assert hz("0.9.99rc74").named("0.9.99", "0.9.99rc74").doubt is not None


def test_the_automatic_update_holds_the_same_one(server, final, tmp_path):  # noqa: F811
    final(verdict=None)
    check = looked(server, tmp_path, "0.9.99rc74")
    assert (check.core, check.held) == (None, "0.9.99")


def test_it_comes_as_soon_as_its_marker_accepts_it_also_before_it_is_latest(hz, final):  # noqa: F811
    final(verdict=True)
    service = hz("0.9.99rc74")
    assert service.plan(current="0.9.99rc74", channel="dev").target == "0.9.99"
    assert service.named("0.9.99", "0.9.99rc74").doubt is None
    service.update(current="0.9.99rc74", channel="dev")
    assert service.installed == [taken("0.9.99")]


@NOT_YET
def test_latest_needs_no_marker_so_nobody_is_stuck_below_it(hz, server, verdict):  # noqa: F811
    server.publish(Release("0.9.99", 5, verdict=verdict))
    server.latest = "0.9.99"
    service = hz("0.9.99rc74")
    assert service.plan(current="0.9.99rc74", channel="dev").target == "0.9.99"
    assert service.named("0.9.99", "0.9.99rc74").doubt is None


@pytest.mark.parametrize("verdict", [True, None, False])
def test_while_nobody_can_say_which_one_is_latest_the_marker_decides(hz, server, final, verdict):  # noqa: F811
    final(verdict=verdict)
    server.latest = "is-not-to-be-had"
    target = hz("0.9.99rc74").plan(current="0.9.99rc74", channel="dev").target
    assert target == ("0.9.99" if verdict else None)


def test_latest_is_asked_only_for_a_final_one_and_once(hz, server, final):  # noqa: F811
    releases = hz("0.9.99rc73")._releases
    releases.latest_version(5)
    assert LATEST not in server.asked  # rc74 passed: nobody needs to know
    final(verdict=False)
    server.publish(Release("0.9.100", 5, verdict=False))
    server.asked.clear()
    assert [candidate.passed for candidate in releases.published("dev", 5)][:2] == [False, False]
    assert server.asked.count(LATEST) == 1
