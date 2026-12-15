"""Automatic updates of hz itself on edge: accepted release candidates only, held with a reason, failing closed.

ADR 0114 step 8. Stable never sees a release candidate; edge installs the newest published, accepted one once old
enough and the hz installed last has soaked, from its wheel bound by the digest GitHub names, asked again just before.
"""

from datetime import timedelta

import pytest

from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import EdgeRelease, ReleaseSource
from heinzel.modules.system.updater import _schedule_edge
from tests.unit.heads.web_auto_update_test import (
    START,
    Releases,
    Result,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    advance,
    updater,
)

pytestmark = pytest.mark.unit
RC = "9.9.10rc1"
DIGEST = "a" * 64


class Edge(Releases):
    """GitHub's releases as edge sees them: the newest is a release candidate, with its wheel and digest."""

    def __init__(self, version=RC, *, published=START - timedelta(minutes=10), accepted=True, digest=DIGEST):
        super().__init__(latest="9.9.9", accepted=accepted)
        self.edge = EdgeRelease(version, f"https://example.invalid/heinzel-{version}.whl", digest, published)
        self.asked: list[str] = []
        self.wheel: EdgeRelease | Exception | None = None
        """What asking the wheel again answers; None: the same release."""

    def edge_release(self, timeout):
        self.asked.append("edge")
        return self.edge

    def edge_wheel(self, version, timeout):
        self.asked.append(f"wheel {version}")
        if isinstance(self.wheel, Exception):
            raise self.wheel
        return self.wheel or self.edge

    def accepted(self, version, timeout):
        self.asked.append(f"accepted {version}")
        return super().accepted(version, timeout)


def on_edge(make_kernel, tmp_path, source, *, hours=0, **options):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, channel="edge", hours=hours, **options)
    kernel.bind(ReleaseSource, source)
    return made, clock, calls, kernel


def test_an_accepted_release_candidate_installs_itself_on_edge_from_its_wheel_and_digest(make_kernel, tmp_path):
    source = Edge()
    made, clock, calls, _ = on_edge(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.digest, made.plan.core_held) == (RC, DIGEST, None)
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert (made.applied[0]["core"], made.applied[0]["digest"]) == (RC, DIGEST)
    assert source.asked[-1] == f"wheel {RC}"  # the digest is asked again just before installing


def test_a_stable_mac_never_sees_a_release_candidate(make_kernel, tmp_path):
    source = Edge(accepted=True)
    source.latest = RC  # even a release source that names a candidate as latest
    made, clock, _, kernel = updater(make_kernel, tmp_path, hours=0)
    kernel.bind(ReleaseSource, source)
    for _ in range(3):
        advance(made, clock, 30 * 60)
    assert (made.plan.core, made.plan.digest, made.plan.core_held) == (None, None, None)
    assert "edge" not in source.asked
    assert all(news["core"] is None and "digest" not in news for news in made.applied)


def test_a_release_candidate_not_accepted_is_held_and_named_with_its_reason(make_kernel, tmp_path):
    made, clock, _, _ = on_edge(make_kernel, tmp_path, Edge(accepted=False))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    status = made.status()
    assert (status.core, status.core_held) == (None, RC)
    assert status.core_held_reason == f"Release candidate {RC} waits: it has not passed its acceptance tests yet."
    assert made.check_schedule()["update_holds"][0] == status.core_held_reason
    assert all(news["core"] is None for news in made.applied)


def test_a_release_candidate_younger_than_the_wait_is_held_without_asking_its_verdict(make_kernel, tmp_path):
    source = Edge(published=START)
    made, clock, _, _ = on_edge(make_kernel, tmp_path, source, hours=6)
    advance(made, clock, 5 * 60)
    assert made.status().core_held_reason == (
        f"Release candidate {RC} waits: it is under 6 hours old; it installs itself from 2026-11-02 15:00 UTC."
    )
    assert f"accepted {RC}" not in source.asked
    unknown = Edge(published=None)
    made, clock, _, _ = on_edge(make_kernel, tmp_path / "unknown", unknown, hours=6)
    advance(made, clock, 5 * 60)
    assert made.plan.core is None
    assert "its age is unknown" in (made.status().core_held_reason or "")


@pytest.mark.parametrize(
    ("wheel", "words"),
    [
        (EdgeRelease(RC, "https://example.invalid/w.whl", "b" * 64), "The wheel of hz 9.9.10rc1 changed"),
        (OSError("404: the release was withdrawn"), "The automatic update didn't work"),
    ],
)
def test_a_wheel_that_changed_or_cant_be_asked_before_installing_installs_nothing(make_kernel, tmp_path, wheel, words):
    source = Edge()
    made, clock, calls, _ = on_edge(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    source.wheel = wheel
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 0}
    assert words in (made.status().message or "")


def test_a_wheel_announced_for_edge_never_installs_after_switching_to_stable(make_kernel, tmp_path):
    made, clock, calls, _ = on_edge(make_kernel, tmp_path, Edge())
    advance(made, clock, 5 * 60)
    stable = made._read_settings().model_copy(update={"update_channel": "stable"})
    made._read_settings = lambda: stable
    assert made._tag_moved({"core": RC, "digest": DIGEST, "plugins": {}, "commit": None}) is not None
    assert calls["update"] == 0


def test_the_same_release_with_another_digest_than_announced_is_held(make_kernel, tmp_path):
    source = Edge()
    made, clock, _, _ = on_edge(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    made.plan.apply_at = None
    source.edge = EdgeRelease(RC, source.edge.wheel, "c" * 64, source.edge.published_at)
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held) == (None, RC)
    assert "its wheel changed since it was found" in (made.plan.core_held_reason or "")


def test_after_an_edge_install_the_next_release_candidate_waits_for_the_soak(make_kernel, tmp_path):
    made, clock, _, kernel = on_edge(make_kernel, tmp_path, Edge(), outcome=Result(updated=True, after=RC))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version=RC, settings=made._read_settings
    )
    assert after.plan.soak_until == clock.now + _schedule_edge.SOAK
    kernel.bind(ReleaseSource, Edge("9.9.10rc2"))
    after.check(clock.now)
    assert (after.plan.core, after.plan.core_held) == (None, "9.9.10rc2")
    assert f"still trying out hz {RC}" in (after.plan.core_held_reason or "")
    clock.now += _schedule_edge.SOAK
    after.check(clock.now)
    assert (after.plan.core, after.plan.core_held) == ("9.9.10rc2", None)


def test_an_older_or_equal_edge_release_is_never_news(make_kernel, tmp_path):
    made, clock, _, _ = on_edge(make_kernel, tmp_path, Edge("0.9.0"))
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.core_held) == (None, None)
