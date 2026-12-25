"""Automatic updates of hz itself on Dev: accepted release candidates only, held with a reason, failing closed.

ADR 0114 step 8, amended 18 Dec. Stable never sees a release candidate; Dev installs the newest published, accepted
one at the first check after it is published (no minimum age unless set by hand, no soak after an install), from its
wheel bound by the digest GitHub names, asked again just before.
"""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from packaging.version import Version

from heinzel import Settings
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import CorePin, Installation, ReleaseSource, WheelRelease
from heinzel.modules.system.doctor import unread_note_checks
from heinzel.modules.system.updater import _schedule_early, _schedule_plan, _schedule_policy
from heinzel.modules.system.updater._schedule_plan import Plan
from heinzel.services.core._durable_state import StateUnreadableError
from heinzel.services.install import _chosen_wheel
from heinzel.services.install._receipt_pins import RELEASE_WHEEL_PREFIX
from tests._local_time import local
from tests.unit.heads.web_auto_update_test import (
    START,
    Receipt,
    Releases,
    Result,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    advance,
    updater,
)

pytestmark = pytest.mark.unit
RC = "9.9.10rc1"
DIGEST = "a" * 64


class DevSource(Releases):
    """GitHub's releases as Dev sees them: the newest is a release candidate, with its wheel and digest."""

    def __init__(self, version=RC, *, published=START - timedelta(minutes=10), accepted=True, digest=DIGEST):
        super().__init__(latest="9.9.9", accepted=accepted)
        self.dev = WheelRelease(version, f"https://example.invalid/heinzel-{version}.whl", digest, published)
        self.marker: str | None = None
        """The wheel digest the acceptance marker names; None: the published wheel's own."""
        self.asked: list[str] = []
        self.wheel: WheelRelease | Exception | None = None
        """What asking the wheel again answers; None: the same release."""

    def dev_release(self, timeout):
        self.asked.append("dev")
        return self.dev

    def release_wheel(self, version, timeout):
        self.asked.append(f"wheel {version}")
        if isinstance(self.wheel, Exception):
            raise self.wheel
        return self.wheel or self.dev

    def accepted(self, version, timeout):
        self.asked.append(f"accepted {version}")
        return super().accepted(version, timeout)

    def accepted_wheel(self, version, timeout):
        if not self.accepted(version, timeout):
            return None
        return self.dev.sha256 if self.marker is None else self.marker


def on_dev(make_kernel, tmp_path, source, *, hours=0, **options):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, channel="dev", hours=hours, **options)
    kernel.bind(ReleaseSource, source)
    return made, clock, calls, kernel


def test_an_accepted_release_candidate_installs_itself_on_dev_from_its_wheel_and_digest(make_kernel, tmp_path):
    source = DevSource()
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.digest, made.plan.core_held) == (RC, DIGEST, None)
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert (made.applied[0]["core"], made.applied[0]["digest"]) == (RC, DIGEST)
    assert source.asked[-1] == f"wheel {RC}"  # the digest is asked again just before installing


class Quick(DevSource):
    """A release every hour, the newest first; `accepted` ones carry their own wheel's digest in the marker."""

    def __init__(self, count, accepted):
        self.train = {
            f"9.9.10rc{n}": WheelRelease(
                f"9.9.10rc{n}", f"https://example.invalid/{n}.whl", f"{n:064x}", START - timedelta(hours=count - n)
            )
            for n in range(1, count + 1)
        }
        super().__init__()
        self.dev, self.passed = self.train[f"9.9.10rc{count}"], accepted

    def older_release(self, channel, below, until, timeout):
        found = [r for r in self.train.values() if Version(r.version) < Version(below) and r.published_at <= until]
        return max(found, key=lambda r: Version(r.version), default=None)

    def release_wheel(self, version, timeout):
        return self.train[version]

    def accepted_wheel(self, version, timeout):
        self.asked.append(f"accepted {version}")
        return self.train[version].sha256 if version in self.passed else None


def test_releases_every_hour_never_keep_hz_where_it_is_when_a_person_set_a_wait(make_kernel, tmp_path):
    source = Quick(9, {f"9.9.10rc{n}" for n in range(1, 10)})
    made, clock, _, _ = on_dev(make_kernel, tmp_path, source, hours=6)
    made.check(clock.now)
    assert (made.plan.core, made.plan.digest, made.plan.core_held) == ("9.9.10rc3", f"{3:064x}", "9.9.10rc9")
    assert "9.9.10rc9 waits: it is under 6 hours old" in made.status().core_held_reason
    assert source.asked == ["dev", "accepted 9.9.10rc3"]  # none that is too new is asked for its verdict
    clock.now += timedelta(hours=1)
    made.check(clock.now)
    assert made.plan.core == "9.9.10rc4"


def test_a_newest_release_without_its_verdict_never_holds_an_accepted_one(make_kernel, tmp_path):
    source = Quick(9, {"9.9.10rc7"})
    made, clock, _, _ = on_dev(make_kernel, tmp_path, source)
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held) == ("9.9.10rc7", "9.9.10rc9")
    assert "has not passed its acceptance tests yet" in made.status().core_held_reason
    source.passed = {"9.9.10rc1"}
    source.asked.clear()
    made.check(clock.now)
    assert made.plan.core is None
    assert source.asked == ["dev", *(f"accepted 9.9.10rc{n}" for n in (9, 8, 7, 6))]  # at most three older ones


def test_an_older_release_is_never_older_than_the_running_one_and_a_failed_look_back_changes_nothing(
    make_kernel, tmp_path, monkeypatch
):
    source = Quick(3, {"9.9.10rc1"})
    made, clock, _, _ = on_dev(make_kernel, tmp_path, source)
    made._version = "9.9.10rc1"
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held) == (None, "9.9.10rc3")

    def away(*_args):
        raise OSError

    monkeypatch.setattr(source, "older_release", away)
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held, made.status().core_checked) == (None, "9.9.10rc3", True)


def test_a_stable_mac_never_sees_a_release_candidate(make_kernel, tmp_path):
    source = DevSource(accepted=True)
    source.latest = RC  # even a release source that names a candidate as latest
    made, clock, _, kernel = updater(make_kernel, tmp_path, hours=0)
    kernel.bind(ReleaseSource, source)
    for _ in range(3):
        advance(made, clock, 30 * 60)
    assert (made.plan.core, made.plan.digest, made.plan.core_held) == (None, None, None)
    assert "dev" not in source.asked
    assert all(news["core"] is None and "digest" not in news for news in made.applied)


def test_a_release_candidate_not_accepted_is_held_and_named_with_its_reason(make_kernel, tmp_path):
    made, clock, _, _ = on_dev(make_kernel, tmp_path, DevSource(accepted=False))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    status = made.status()
    assert (status.core, status.core_held) == (None, RC)
    assert status.core_held_reason == f"Release candidate {RC} waits: it has not passed its acceptance tests yet."
    assert made.check_schedule()["update_holds"][0] == status.core_held_reason
    assert all(news["core"] is None for news in made.applied)


def test_a_release_candidate_younger_than_the_wait_is_held_without_asking_its_verdict(make_kernel, tmp_path):
    source = DevSource(published=START)
    made, clock, _, _ = on_dev(make_kernel, tmp_path, source, hours=6)
    advance(made, clock, 5 * 60)
    assert made.status().core_held_reason == (
        f"Release candidate {RC} waits: it is under 6 hours old; it installs itself from {local('2026-11-02 15:00')}."
    )
    assert f"accepted {RC}" not in source.asked
    unknown = DevSource(published=None)
    made, clock, _, _ = on_dev(make_kernel, tmp_path / "unknown", unknown, hours=6)
    advance(made, clock, 5 * 60)
    assert made.plan.core is None
    assert "its age is unknown" in (made.status().core_held_reason or "")


@pytest.mark.parametrize(
    ("wheel", "words"),
    [
        (WheelRelease(RC, "https://example.invalid/w.whl", "b" * 64), "The wheel of hz 9.9.10rc1 changed"),
        (OSError("404: the release was withdrawn"), "The automatic update didn't work"),
    ],
)
def test_a_wheel_that_changed_or_cant_be_asked_before_installing_installs_nothing(make_kernel, tmp_path, wheel, words):
    source = DevSource()
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    source.wheel = wheel
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 0}
    assert words in (made.status().message or "")


def test_a_wheel_announced_for_dev_never_installs_after_switching_to_stable(make_kernel, tmp_path):
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, DevSource())
    advance(made, clock, 5 * 60)
    stable = made._read_settings().model_copy(update={"update_channel": "stable"})
    made._read_settings = lambda: stable
    assert made._tag_moved({"core": RC, "digest": DIGEST, "plugins": {}, "commit": None}) is not None
    assert calls["update"] == 0


@pytest.mark.parametrize("marker", ["c" * 64, ""])
def test_a_release_whose_marker_accepted_another_wheel_or_none_is_held(make_kernel, tmp_path, marker):
    source = DevSource()
    source.marker = marker  # another digest, or an accepted marker not bound to any wheel
    made, clock, _, _ = on_dev(make_kernel, tmp_path, source)
    for _ in range(3):
        advance(made, clock, 6 * 60)
    assert (made.plan.core, made.plan.core_held) == (None, RC)
    assert all(news["core"] is None for news in made.applied)  # only the plugin moved
    assert "is not the one its acceptance tests passed" in (made.status().core_held_reason or "")


def test_a_wheel_replaced_under_its_tag_stays_held_for_good_also_after_the_retry(make_kernel, tmp_path):
    source = DevSource()
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source)
    advance(made, clock, 5 * 60)
    assert made.plan.core == RC
    # The wheel and its marker are replaced together after this Mac saw the release.
    source.dev = WheelRelease(RC, source.dev.wheel, "c" * 64, source.dev.published_at)
    advance(made, clock, 30)  # the install-time re-ask refuses
    assert calls["update"] == 0
    for _ in range(80):  # past the 6 hour retry, a check every few minutes
        advance(made, clock, 6 * 60)
    assert (made.plan.core, made.plan.core_held) == (None, RC)
    assert all(news["core"] is None for news in made.applied)  # only the plugin moved
    assert "its wheel was replaced after it was published" in (made.status().core_held_reason or "")
    source.dev = WheelRelease("9.9.10rc2", source.dev.wheel, "c" * 64, source.dev.published_at)
    advance(made, clock, 6 * 60)  # the next candidate is a new release, judged on its own
    assert made.plan.core == "9.9.10rc2"


def test_after_a_dev_install_the_next_release_candidate_installs_at_the_next_check(make_kernel, tmp_path):
    made, clock, _, kernel = on_dev(make_kernel, tmp_path, DevSource(), outcome=Result(updated=True, after=RC))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version=RC, settings=made._read_settings
    )
    kernel.bind(ReleaseSource, DevSource("9.9.10rc2"))
    after.check(clock.now)  # no soak after a Dev install (owner, 18 Dec)
    assert (after.plan.core, after.plan.core_held, after.plan.core_held_reason) == ("9.9.10rc2", None, None)


def test_a_plan_saved_with_a_soak_loads_and_the_soak_holds_nothing(make_kernel, tmp_path):
    made, clock, _, kernel = on_dev(make_kernel, tmp_path, DevSource(), outcome=Result(updated=True, after=RC))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    saved = json.loads(made._path.read_text())
    saved["soak_until"] = (clock.now + timedelta(hours=1)).isoformat()  # what an hz before 18 Dec wrote
    made._path.write_text(json.dumps(saved))
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version=RC, settings=made._read_settings
    )
    kernel.bind(ReleaseSource, DevSource("9.9.10rc2"))
    after.check(clock.now)
    assert (after.plan.core, after.plan.core_held) == ("9.9.10rc2", None)


def test_on_dev_a_release_candidate_published_a_minute_ago_installs_without_a_minimum_age(make_kernel, tmp_path):
    source = DevSource(published=START)
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source, hours=None)  # nobody set a minimum age
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.core_held) == (RC, None)
    advance(made, clock, 30)
    assert calls["update"] == 1


def test_a_minimum_age_set_by_hand_still_holds_a_release_candidate_on_dev(make_kernel, tmp_path):
    made, clock, _, _ = on_dev(make_kernel, tmp_path, DevSource(published=START), hours=6)
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.core_held) == (None, RC)


@pytest.mark.parametrize(
    ("channel", "aged", "hours"),
    [
        ("dev", {}, 0),
        ("dev", {"auto_update_min_age_hours": 6}, 6),
        ("dev", {"auto_update_min_age_hours": 2}, 2),
        ("stable", {}, 6),
        ("stable", {"auto_update_min_age_hours": 0}, 0),
    ],
)
def test_the_minimum_age_of_hz_is_0_on_dev_unless_set_and_6_hours_on_stable(channel, aged, hours):
    settings = Settings(update_channel=channel, **aged)
    assert _schedule_early.core_min_age_hours(settings) == hours
    changed = Settings(**aged).model_copy(update={"update_channel": channel})  # as the web server reads it again
    assert _schedule_early.core_min_age_hours(changed) == hours


def test_dev_checks_every_minute_and_stable_every_half_hour(make_kernel, tmp_path):
    made, clock, _, _ = on_dev(make_kernel, tmp_path, DevSource())
    advance(made, clock, 5 * 60)
    first = made._next_check
    advance(made, clock, (first - clock.now).total_seconds())
    assert timedelta(minutes=1) <= made._next_check - clock.now <= timedelta(minutes=1, seconds=15)
    stable, stable_clock, _, _ = updater(make_kernel, tmp_path / "stable")
    advance(stable, stable_clock, 5 * 60)
    advance(stable, stable_clock, (stable._next_check - stable_clock.now).total_seconds())
    assert stable._next_check - stable_clock.now >= timedelta(minutes=30)


@pytest.mark.parametrize(
    ("running", "dev", "news"),
    [
        ("9.9.10rc1", "9.9.10rc1", False),  # equal
        ("9.9.10", "9.9.10rc2", False),  # never back to a candidate of the running release
        ("1.0.0", "0.9.0", False),
        ("9.9.10rc1", "9.9.10rc2", True),
        ("9.9.10rc1", "9.9.10", True),
    ],
)
def test_only_a_newer_dev_release_is_news(running, dev, news):
    release = WheelRelease(dev, "https://example.invalid/w.whl", DIGEST, START)
    found = _schedule_early.early_core(
        release, running=running, hours=0, now=START, seen=(None, None), accepted=lambda _: DIGEST
    )
    assert (found.core == dev) is news
    assert found.held is None


def test_only_a_newer_accepted_dev_target_gets_a_fresh_attempt_after_a_failure(make_kernel, tmp_path):
    source = DevSource()
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    retry = made.plan.retry_at
    assert retry is not None
    assert calls["update"] == 1
    advance(made, clock, 30 * 60)
    assert made.plan.retry_at == retry
    source.dev = DevSource("9.9.10rc2").dev
    source.marker = "b" * 64
    advance(made, clock, 30 * 60)
    assert made.plan.retry_at == retry
    assert made.plan.core is None
    source.marker = DIGEST
    advance(made, clock, 30 * 60)
    assert made.plan.retry_at is None
    assert made.plan.failed_reason == "uv failed"
    assert made.plan.failed_tool is None
    assert not made.plan.failed_gate
    assert made.status().phase == "countdown"
    advance(made, clock, 30)
    assert calls["update"] == 2
    assert made.applied[-1]["core"] == "9.9.10rc2"


@pytest.mark.parametrize(
    "change",
    [
        {"postponements": 1},
        {"refused": {"core": RC, "plugins": {}}},
        {"blocked": "plugin choice"},
        {"applying": True},
        {"failed_target": RC},
        {"failed_target": "invalid"},
        {"failed_on": None},
    ],
)
def test_a_new_dev_check_respects_existing_safety_and_user_holds(change):
    retry = START + timedelta(hours=6)
    plan = Plan(retry_at=retry, window_at=retry, failed_on="9.9.9", failed_target="9.9.9")
    plan = replace(Plan.from_json(plan.to_json()), **change)
    check = _schedule_early.CoreCheck(core=RC, digest=DIGEST, seen=(RC, DIGEST))
    check.retry_new_release(plan, START)
    assert plan.retry_at == plan.window_at == retry


def test_a_legacy_dev_failure_can_retry_only_a_newer_target():
    retry = START + timedelta(hours=6)
    plan = Plan(retry_at=retry, window_at=retry, failed_on="9.9.9", seen_version=RC)
    _schedule_early.CoreCheck(core=RC, digest=DIGEST, seen=(RC, DIGEST)).retry_new_release(plan, START)
    assert plan.retry_at == retry
    newer = "9.9.10rc2"
    _schedule_early.CoreCheck(core=newer, digest=DIGEST, seen=(newer, DIGEST)).retry_new_release(plan, START)
    assert plan.retry_at is None
    assert plan.window_at == START


def test_a_repair_and_newer_accepted_dev_wheel_respect_a_postponement(make_kernel, tmp_path, monkeypatch):
    tool = ["generation-1"]
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: tool[0])
    source = DevSource()
    made, clock, calls, _ = on_dev(make_kernel, tmp_path, source, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    retry = made.plan.retry_at
    assert retry is not None
    assert calls["update"] == 1
    made.postpone()
    source.dev = DevSource("9.9.10rc2").dev
    tool[0] = "generation-2"
    advance(made, clock, 30 * 60)
    assert made.plan.core == "9.9.10rc2"
    assert made.plan.window_at == retry + timedelta(hours=1)
    assert made.plan.apply_at is None


WHEEL = f"{RELEASE_WHEEL_PREFIX}1.0.0/heinzel-1.0.0-py3-none-any.whl"


@pytest.mark.parametrize(
    ("channel", "sign", "updates"),
    [
        ("stable", "own", True),
        ("stable", "seen", True),  # an installation stuck since before the note, which followed Dev
        ("stable", None, False),  # chosen with an earlier hz, which wrote no note: it stays a pin
        ("stable", "chosen", False),
        ("stable", "chosen and seen", False),
        ("beta", None, True),  # as before: Beta and Dev move a release wheel on
        ("dev", None, True),
        ("dev", "chosen", False),
        ("main", "own", False),
    ],
)
def test_a_release_wheel_updates_itself_only_when_hz_chose_it(make_kernel, tmp_path, channel, sign, updates):
    """An installation that went back from Beta to Stable said "pinned" and never updated itself again."""
    made, _, _, kernel = updater(make_kernel, tmp_path, channel=channel)
    kernel.resolve(Installation).pin = CorePin("url", f"heinzel @ {WHEEL}", ref=WHEEL)
    state = kernel.settings.state_dir
    if sign == "own":
        _chosen_wheel.note_own(state, f"heinzel @ {WHEEL}#sha256={'a' * 64}")
    if sign and "chosen" in sign:
        _chosen_wheel.note_chosen(state, WHEEL)
    if sign and "seen" in sign:
        with made._editing() as plan:
            plan.seen_version, plan.seen_digest = "1.0.0", "a" * 64
        assert made._path == state / _chosen_wheel.PLAN  # where the note's reader looks
    assert (made.reason() is None) is updates


def test_a_rollback_to_an_earlier_own_wheel_is_still_hzs_own_and_a_chosen_one_ends_with_the_next(tmp_path):
    def pin(version):
        wheel = WHEEL.replace("1.0.0", version)
        return CorePin("url", f"heinzel @ {wheel}", ref=wheel)

    for number in range(3):
        _chosen_wheel.note_own(tmp_path, pin(f"1.0.{number}").requirement)
    assert all(_chosen_wheel.follows(tmp_path, pin(f"1.0.{number}"), "stable") for number in range(3))
    _chosen_wheel.note_chosen(tmp_path, pin("1.0.1").requirement)  # a person goes back to one of them on purpose
    assert not _chosen_wheel.follows(tmp_path, pin("1.0.1"), "stable")
    assert _chosen_wheel.follows(tmp_path, pin("1.0.2"), "stable")
    (tmp_path / _chosen_wheel.NOTE).write_text("damaged")
    assert not _chosen_wheel.follows(tmp_path, pin("1.0.2"), "stable")  # nobody knows: never undone


DAMAGE = [b"damaged", b"[]", b'{"chosen": 5}', b'{"own": "x"}', b"\xff\xfe\x00", b"[" * 99_999]


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_choice_nobody_can_read_stays_a_choice_until_a_person_chooses_again(make_kernel, tmp_path, damage):
    """The note was then taken for empty: on Beta and Dev hz replaced a release a person had chosen."""
    made, _, _, kernel = updater(make_kernel, tmp_path, channel="dev")
    pin = kernel.resolve(Installation).pin = CorePin("url", f"heinzel @ {WHEEL}", ref=WHEEL)
    state = kernel.settings.state_dir
    _chosen_wheel.note_chosen(state, WHEEL)
    assert made.reason() == _schedule_policy.PINNED  # known: chosen
    note = state / _chosen_wheel.NOTE
    note.write_bytes(damage)
    assert made.reason() == _chosen_wheel.UNSURE  # what Settings shows
    [check] = unread_note_checks(kernel)
    assert check.name == "chosen release"
    assert check.fix == f"hz system update; or, to keep this release: hz system update --source {WHEEL}"
    _chosen_wheel.note_own(state, WHEEL.replace("1.0.0", "1.0.1"))  # another note is written: hz still can't tell
    assert made.reason() == _chosen_wheel.UNSURE
    _chosen_wheel.start_again(state, pin)  # as `hz system update` by hand
    assert made.reason() is None
    assert unread_note_checks(kernel) == []
    assert list(note.parent.glob(f"{note.name}.damaged-*"))


def test_a_note_that_cannot_be_read_now_is_a_choice_and_is_never_put_aside(make_kernel, tmp_path):
    made, _, _, kernel = updater(make_kernel, tmp_path, channel="dev")
    pin = kernel.resolve(Installation).pin = CorePin("url", f"heinzel @ {WHEEL}", ref=WHEEL)
    note = kernel.settings.state_dir / _chosen_wheel.NOTE
    note.mkdir(parents=True)  # no file that can be read, for every user
    assert made.reason() == _chosen_wheel.UNREAD
    [check] = unread_note_checks(kernel)
    assert str(note) in check.fix
    with pytest.raises(StateUnreadableError):
        _chosen_wheel.start_again(kernel.settings.state_dir, pin)
    assert note.is_dir()
    note.rename(note.with_name(f"{note.name}.unreadable"))  # as the doctor says for a list that stays unreadable
    assert made.reason() == _chosen_wheel.UNSURE  # moved away is not "never written"


def test_starting_again_keeps_a_choice_that_is_known(tmp_path):
    pin = CorePin("url", f"heinzel @ {WHEEL}", ref=WHEEL)
    _chosen_wheel.note_chosen(tmp_path, WHEEL)
    _chosen_wheel.start_again(tmp_path, pin)
    assert not _chosen_wheel.follows(tmp_path, pin, "dev")
    (tmp_path / _chosen_wheel.NOTE).write_text("damaged")
    _chosen_wheel.note_chosen(tmp_path, WHEEL)  # chosen after the damage: known again
    _chosen_wheel.start_again(tmp_path, pin)
    assert not _chosen_wheel.unsure(tmp_path, pin)
    assert not _chosen_wheel.follows(tmp_path, pin, "dev")


def test_the_message_after_an_update_to_a_build_stays():
    plan = Plan(message=_schedule_plan.success_message("0.9.100.dev31"))
    _schedule_plan.settle(plan, "0.9.100.dev31", START)
    assert "0.9.100-dev.31" in (plan.message or "")
    _schedule_plan.settle(plan, "0.9.100.dev32", START)
    assert plan.message is None
