"""On Dev and Beta hz offers the newest release that passed its tests, and says what it left out (ADR 0209).

Every test asks a made-up release server on 127.0.0.1 (`tests/fixtures/release_server.py`) the way hz asks GitHub and
PyPI. The case that led here: 0.9.99rc75 carried a marker that said "not accepted", and `hz system update` installed it.
"""

from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import get_logger
from heinzel.modules import system
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system._service import DEFAULT_REPOSITORY, GitHubReleases, SystemService
from heinzel.modules.system.doctor import release_check
from heinzel.modules.system.updater import _github_kept, _update_channels
from heinzel.modules.system.updater._schedule_early import check_early_core
from heinzel.modules.system.updater._schedule_plan import Plan
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.core._prompter import Prompter, ScriptedPrompter
from heinzel.services.install._channels import shown_version
from tests.fixtures.release_server import Release, ReleaseServer, digest
from tests.unit.runtime.updater.system_update_test import (
    FakeUv,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    installation,
    isolated_python,  # noqa: F401 - the same
)

pytestmark = pytest.mark.unit
FAILED = "0.9.99rc75 did not pass its tests, so it is left out."
TESTING = "0.9.99rc76 is still being tested, it can come in about half an hour."


def wheel(version):
    return f"https://github.com/{DEFAULT_REPOSITORY}/releases/download/v{version}/heinzel-{version}-py3-none-any.whl"


@pytest.fixture
def server(monkeypatch):
    """What was published on 25 Dec 2026: Stable, a candidate that passed, and a newer one that did not."""
    known = ReleaseServer(
        Release("0.9.98", 5 * 24 * 60),
        Release("0.9.99rc73", 300),
        Release("0.9.99rc74", 200),
        Release("0.9.99rc75", 100, verdict=False),
    )
    monkeypatch.setattr(_update_channels, "_today", {})
    with known.running() as running:
        running.takes_over(monkeypatch)
        yield running


@pytest.fixture
def hz(server, tmp_path):
    """`hz(version, channel)`: the updater of an hz installed as Dev does it; `installed` is what it installs."""

    def made(version, channel="dev"):
        folder = tmp_path / f"{version}-{channel}"
        folder.mkdir(exist_ok=True)
        target = installation(folder, f'url = "{wheel(version)}"', FakeUv(version))
        target.installed_versions = lambda _names: {"heinzel-acme": "1.0.0"}
        service = UpdateService(target, GitHubReleases(DEFAULT_REPOSITORY, channel, folder / "cache"))
        service.installed = []

        def install(core, *_args, current, latest, **_kwargs):
            service.installed.append(core)
            return UpdateResult(
                before=current,
                after=latest,
                latest=latest,
                pinned_to=None,
                updated=True,
                message=f"Updated hz {current} → {latest}",
                next=[],
            )

        service._install = install
        service._with_plugins = lambda result, *_rest: result
        return service

    return made


def taken(version):
    return f"heinzel @ {wheel(version)}#sha256={digest(version)}"


# --- "0.9.99rc75 did not pass its tests, so it is left out" ----------------------------------------------------------


def test_the_plan_names_the_newest_that_passed_and_says_what_was_left_out(hz):
    plan = hz("0.9.99rc73").plan(current="0.9.99rc73", channel="dev")
    assert (plan.latest, plan.target) == ("0.9.99rc74", "0.9.99rc74")
    assert plan.core == "hz 0.9.99rc73 → 0.9.99rc74"
    assert plan.left_out == FAILED


def test_the_update_installs_the_newest_that_passed_with_its_own_digest_and_says_so(hz):
    service = hz("0.9.99rc73")
    result = service.update(current="0.9.99rc73", channel="dev")
    assert service.installed == [taken("0.9.99rc74")]
    assert result.message.splitlines() == ["Updated hz 0.9.99rc73 → 0.9.99rc74", FAILED]
    assert FAILED in system.render_update(result).plain.splitlines()  # what the terminal shows


def test_with_the_newest_that_passed_nothing_is_offered_and_the_reason_is_named(hz):
    service = hz("0.9.99rc74")
    plan = service.plan(current="0.9.99rc74", channel="dev")
    assert (plan.target, plan.left_out) == (None, FAILED)
    assert plan.core == "hz 0.9.99rc74 stays: it is the newest release on Dev that passed its tests."
    result = service.update(current="0.9.99rc74", channel="dev")
    assert service.installed == []
    assert result.message.splitlines() == [plan.core, FAILED]
    shown = system.render_update(result).plain.splitlines()
    assert shown[0].endswith("newest release that passed its tests")
    assert shown[1:] == [FAILED, "Everything is up to date."]


def test_the_channel_names_what_it_gives_today_and_what_it_left_out(hz):
    service = hz("0.9.99rc73")
    assert service.channel_today("dev") == ("0.9.99rc74", True)
    summary = service.channel_summary("dev", "0.9.99rc73")
    assert "to Dev 0.9.99rc74" in summary
    assert summary.splitlines()[-1] == FAILED
    assert service.channel_statement("stable", "dev", "0.9.98").count(FAILED) == 1


def test_a_marker_for_another_wheel_did_not_pass_this_one(hz, server):
    server.publish(Release("0.9.99rc76", 50, accepted_wheel="e" * 64))
    plan = hz("0.9.99rc74").plan(current="0.9.99rc74", channel="dev")
    assert (plan.target, plan.left_out) == (None, "0.9.99rc76 did not pass its tests, so it is left out.")


def test_a_candidate_with_a_plain_number_is_judged_the_same_on_beta_and_on_dev(hz, server):
    server.publish(Release("0.9.100", 300, flagged=True), Release("0.9.101", 90, verdict=False, flagged=True))
    for channel in ("beta", "dev"):
        plan = hz("0.9.98", channel).plan(current="0.9.98", channel=channel)
        assert (plan.target, plan.left_out) == ("0.9.100", "0.9.101 did not pass its tests, so it is left out.")


def test_stable_is_never_asked_for_a_marker_and_never_left_out(hz, server):
    server.publish(Release("0.9.99", 10, verdict=None))
    plan = hz("0.9.99rc74").plan(current="0.9.99rc74", channel="dev")
    assert (plan.target, plan.left_out, server.markers()) == ("0.9.99", None, [])


def test_a_long_row_of_failures_is_asked_a_few_times_and_then_only_stable_counts(hz, server):
    server.publish(*(Release(f"0.9.99rc{n}", 200 - n, verdict=False) for n in range(80, 120)))
    plan = hz("0.9.98").plan(current="0.9.98", channel="dev")
    assert (plan.latest, plan.target) == ("0.9.98", None)
    assert plan.left_out == "0.9.99rc119 did not pass its tests, so it is left out."
    assert len(server.markers()) <= 8


# --- "0.9.99rc76 is still being tested, it can come in about half an hour" -------------------------------------------


def test_a_release_without_a_verdict_is_still_being_tested_for_three_quarters_of_an_hour(hz, server):
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    service = hz("0.9.99rc74")
    plan = service.plan(current="0.9.99rc74", channel="dev")
    assert (plan.latest, plan.target, plan.left_out) == ("0.9.99rc74", None, TESTING)
    assert service.update(current="0.9.99rc74", channel="dev").message.splitlines()[-1] == TESTING
    assert service.installed == []


@pytest.mark.parametrize(("minutes", "said"), [(44, TESTING), (46, "Nobody could test 0.9.99rc76, so it is left out.")])
def test_after_that_nobody_could_test_it(hz, server, minutes, said):
    server.publish(Release("0.9.99rc76", minutes, verdict=None))
    assert hz("0.9.99rc74").plan(current="0.9.99rc74", channel="dev").left_out == said


def test_it_comes_as_soon_as_it_passed_and_the_plan_shown_before_no_longer_holds(hz, server):
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    service = hz("0.9.99rc74")
    before = service.plan(current="0.9.99rc74", channel="dev")
    server.publish(Release("0.9.99rc77", 5, verdict=False))
    assert service.plan(current="0.9.99rc74", channel="dev").token == before.token  # nothing else would be installed
    server.publish(Release("0.9.99rc76", 20))
    after = service.plan(current="0.9.99rc74", channel="dev")
    assert after.target == "0.9.99rc76"
    assert after.token != before.token


def test_the_verdict_counts_while_githubs_hourly_requests_are_used_up(hz, server):
    server.rate_limited = True
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    plan = hz("0.9.99rc73").plan(current="0.9.99rc73", channel="dev")
    assert (plan.target, plan.left_out) == ("0.9.99rc74", TESTING)


# --- no answer about the marker --------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", [503, 403, b"<html>sign in to this network</html>", b"x" * 5000])
def test_without_an_answer_about_the_tests_nothing_newer_is_offered_and_it_is_said(hz, server, answer):
    server.publish(Release("0.9.99rc76", 50, verdict=answer))
    service = hz("0.9.99rc73")
    plan = service.plan(current="0.9.99rc73", channel="dev")
    assert (plan.latest, plan.target) == (None, None)  # not even rc74: nobody knows what rc76 would have been
    assert plan.core == "hz 0.9.99rc73 stays: hz couldn't ask whether 0.9.99rc76 passed its tests."
    reached = []
    service._with_plugins = lambda result, *_rest: reached.append("plugins") or result
    result = service.update(current="0.9.99rc73", channel="dev")
    assert (service.installed, result.updated, result.message) == ([], False, plan.core)
    assert reached == ["plugins"]  # the plan names what moves there, and that has nothing to do with hz's own tests
    assert system.render_update(result).plain.splitlines() == [
        " ! hz 0.9.99rc73              stays: hz couldn't ask whether 0.9.99rc76 passed its tests",
        "Finished with warnings: the lines marked ! or ✗ say what finishes the job.",
    ]
    assert service.channel_today("dev") == (None, False)
    assert "couldn't ask whether 0.9.99rc76 passed its tests" in service.channel_summary("dev", "0.9.99rc73")


def test_the_installed_version_needs_no_answer_to_stay(hz, server):
    server.publish(Release("0.9.99rc76", 50, verdict=503))
    service = hz("0.9.99rc76")
    assert not service.update(current="0.9.99rc76", channel="dev").updated
    assert service.plan(current="0.9.99rc76", channel="dev").core.startswith("hz 0.9.99rc76 stays")
    kept = ReleaseCache(service._releases.cache_dir)
    assert kept.newer_than("0.9.99rc74", "dev") is None  # no hint for another hz here: nobody said it passed


def test_sources_that_fall_silent_are_not_told_as_nothing_passed(hz, server, monkeypatch):
    server.rate_limited = True
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    whole, silent = server.answer, ("rc75-py3-none-any.whl", "rc74-py3-none-any.whl")
    monkeypatch.setattr(
        server, "answer", lambda host, path: (503, {}, b"") if path.endswith(silent) else whole(host, path)
    )
    plan = hz("0.9.99rc73").plan(current="0.9.99rc73", channel="dev")
    assert plan.target is None
    assert "passed its tests" not in plan.core


# --- never back, and told --------------------------------------------------------------------------------------------


def test_who_has_a_version_that_failed_keeps_it_and_is_told(hz):
    service = hz("0.9.99rc75")
    plan = service.plan(current="0.9.99rc75", channel="dev")
    assert plan.target is None
    assert plan.left_out == (
        "hz 0.9.99rc75, which you have, did not pass its tests; the next one that passes replaces it."
    )
    result = service.update(current="0.9.99rc75", channel="dev")
    assert (service.installed, result.after, result.updated) == ([], "0.9.99rc75", False)
    assert plan.left_out in result.message
    assert plan.left_out in service.channel_summary("dev", "0.9.99rc75")


def test_who_has_a_failed_version_is_told_of_it_and_of_the_one_being_tested(hz, server):
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    said = hz("0.9.99rc75").plan(current="0.9.99rc75", channel="dev").left_out
    assert said.splitlines()[0] == TESTING
    assert said.splitlines()[1].startswith("hz 0.9.99rc75, which you have, did not pass")


# --- by its number --------------------------------------------------------------------------------------------------


def test_a_version_by_its_number_is_a_new_look_at_the_plugins_as_well(hz, monkeypatch):
    asked = []
    monkeypatch.setattr(_github_kept, "get_json", lambda url, *_rest: asked.append(url) or {})
    kept, url = _github_kept.KeptAnswers(), "https://api.github.com/repos/org/heinzel-acme/tags"
    kept(url, None, 1.0)
    kept(url, None, 1.0)
    assert asked == [url]
    hz("0.9.99rc74").named("0.9.99rc75", "0.9.99rc74")
    kept(url, None, 1.0)
    assert asked == [url, url]


def command(service, version, *, channel="dev", running="0.9.99rc74", prompter=None, **options):
    """`hz system update VERSION` in hz `running` on `channel`; `prompter` is the person at the terminal, if any."""
    kernel = SimpleNamespace(
        provides=lambda _type: False,
        resolve=lambda _type: prompter or Prompter(),
        settings=Settings(update_channel=channel, auto_update=False),
    )
    here = {name: partial(getattr(service, name), current=running) for name in ("plan", "update", "named")}
    return system.update(SimpleNamespace(**here), kernel, version, **options)


def test_a_version_that_failed_installs_by_its_number_after_a_yes_at_the_terminal(hz):
    service, person = hz("0.9.99rc74"), ScriptedPrompter(answers=["y"])
    result = command(service, "0.9.99rc75", prompter=person)
    assert "0.9.99rc75 did not pass its tests. Install it all the same?" in "\n".join(person.transcript)
    assert service.installed == [taken("0.9.99rc75")]
    assert "0.9.99rc75 did not pass its tests" in result.message
    assert "You asked for it by its number" in system.render_update(result).plain


@pytest.mark.parametrize("answer", ["n", ""])
def test_anything_but_a_yes_leaves_it(hz, answer):
    service = hz("0.9.99rc74")
    result = command(service, "0.9.99rc75", prompter=ScriptedPrompter(answers=[answer]))
    assert (service.installed, result.updated) == ([], False)
    assert system.render_update(result).plain == f"hz {shown_version(system.__version__)} stays; nothing was changed."


def test_a_version_still_being_tested_says_so(hz, server):
    server.publish(Release("0.9.99rc76", 10, verdict=None))
    person = ScriptedPrompter(answers=["y"])
    command(hz("0.9.99rc74"), "0.9.99rc76", prompter=person)
    assert "0.9.99rc76 is still being tested. Install it all the same?" in "\n".join(person.transcript)


def test_without_a_terminal_only_yes_installs_a_version_that_did_not_pass(hz):
    service = hz("0.9.99rc74")
    with pytest.raises(HeinzelError, match=r"0\.9\.99rc75 did not pass its tests.*--yes"):
        command(service, "0.9.99rc75")
    assert service.installed == []
    command(service, "0.9.99rc75", yes=True)
    assert service.installed == [taken("0.9.99rc75")]


def test_a_version_that_passed_needs_no_yes(hz):
    service = hz("0.9.99rc73")
    command(service, "0.9.99rc74", running="0.9.99rc73")  # nobody is there to ask
    assert service.installed == [taken("0.9.99rc74")]


def test_the_installed_version_by_its_number_changes_nothing_and_asks_nothing(hz):
    service = hz("0.9.99rc75")
    result = command(service, "0.9.99rc75", running="0.9.99rc75")
    assert (service.installed, result.updated) == ([], False)


def test_the_preview_of_a_version_by_its_number_asks_and_changes_nothing(hz):
    service = hz("0.9.99rc74")
    result = command(service, "0.9.99rc75", preview=True)
    assert (service.installed, result.previewed, result.plan.target) == ([], True, "0.9.99rc75")
    assert result.plan.left_out == "0.9.99rc75 did not pass its tests."
    assert result.next == ["hz system update 0.9.99rc75"]


@pytest.mark.parametrize("channel", ["stable", "beta", "main"])
def test_only_dev_takes_a_version_by_its_number(hz, server, channel):
    service = hz("0.9.99rc74", "beta" if channel == "beta" else "stable")
    for options in ({}, {"yes": True}):
        with pytest.raises(HeinzelError, match="Only Dev takes a version by its number"):
            command(service, "0.9.99rc75", channel=channel, **options)
    assert (service.installed, server.asked) == ([], [])


@pytest.mark.parametrize(
    ("version", "said"),
    [
        ("0.9.99rc73", r"older than 0\.9\.99rc74, which you have; hz never goes back"),
        ("0.9.99rc99", r"0\.9\.99rc99 can't be installed"),
        ("newest", "`newest` is no version"),
    ],
)
def test_a_number_that_is_older_unknown_or_none_is_refused(hz, version, said):
    service = hz("0.9.99rc74")
    with pytest.raises(HeinzelError, match=said):
        command(service, version, yes=True)
    assert service.installed == []


def test_a_source_and_a_number_together_are_refused(hz):
    with pytest.raises(HeinzelError, match="--source"):
        command(hz("0.9.99rc74"), "0.9.99rc75", source="git+https://example.test/x@v1", yes=True)


# --- what hz remembers: the notice, Settings, Doctor and the command line ---------------------------------------------


def test_the_kept_release_is_the_newest_that_passed(server, tmp_path):
    cache = ReleaseCache(tmp_path)
    cache.refresh(GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path), 5)
    assert (cache.latest, cache.error) == ("0.9.99rc74", None)
    assert cache.newer_than("0.9.99rc73", "dev") == "0.9.99rc74"
    assert cache.newer_than("0.9.99rc74", "dev") is None


def test_what_a_plan_on_dev_learned_is_what_the_hints_say_next(hz):
    service = hz("0.9.99rc73")
    cache = ReleaseCache(service._releases.cache_dir)
    cache.remember("0.9.98")  # Stable's, asked just before the change to Dev
    service.plan(current="0.9.99rc73", channel="dev")
    assert (cache.newer_than("0.9.99rc73", "dev"), cache.channel) == ("0.9.99rc74", "dev")


def test_a_look_at_a_channel_nobody_follows_changes_no_hint(hz):
    service = hz("0.9.98", "stable")
    cache = ReleaseCache(service._releases.cache_dir)
    cache.remember("0.9.98")
    service.channel_summary("dev", "0.9.98")
    assert (cache.latest, cache.channel) == ("0.9.98", "stable")


def test_no_answer_about_the_tests_keeps_what_was_known(server, tmp_path):
    cache = ReleaseCache(tmp_path)
    source = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    cache.refresh(source, 5)
    server.publish(Release("0.9.99rc76", 50, verdict=503))
    cache.refresh(GitHubReleases(DEFAULT_REPOSITORY, "dev"), 5)
    assert cache.latest == "0.9.99rc74"
    assert "couldn't ask whether 0.9.99rc76 passed its tests" in cache.error


@pytest.mark.parametrize(
    "left_by_an_older_hz", ['{"latest": "0.9.99rc75", "channel": "dev"}', '{"latest": "0.9.99rc75"}']
)
def test_what_an_older_hz_kept_without_asking_for_the_tests_is_no_news(tmp_path, left_by_an_older_hz):
    cache = ReleaseCache(tmp_path)
    cache.path.write_text(left_by_an_older_hz)
    assert cache.newer_than("0.9.99rc74", "dev") is None
    cache.stamp(error="offline")
    assert cache.newer_than("0.9.99rc74", "dev") is None


def test_doctor_says_that_the_installed_version_is_ahead_of_what_passed(monkeypatch, tmp_path):
    from heinzel.modules.system import doctor

    monkeypatch.setattr(doctor, "__version__", "0.9.99rc75")
    settings = Settings(update_channel="dev", cache_dir=tmp_path)
    ReleaseCache(tmp_path).remember("0.9.99rc74", channel="dev")
    detail = release_check(settings).detail
    assert "up to date" not in detail
    assert "0.9.99rc75 is newer than the newest release on Dev that passed its tests, 0.9.99rc74" in detail


def test_stables_release_kept_before_the_switch_to_dev_is_not_called_devs(monkeypatch, tmp_path):
    from heinzel.modules.system import doctor

    monkeypatch.setattr(doctor, "__version__", "0.9.99rc75")
    ReleaseCache(tmp_path).remember("0.9.98")
    assert "on Dev" not in release_check(Settings(update_channel="dev", cache_dir=tmp_path)).detail


def test_asking_for_the_latest_release_on_dev_names_and_keeps_what_passed(server, make_kernel, tmp_path):
    kernel = make_kernel(settings_=Settings(update_channel="dev", cache_dir=tmp_path))
    assert SystemService(kernel).release(None).latest == "0.9.99rc74"
    assert ReleaseCache(tmp_path).newer_than("0.9.99rc73", "dev") == "0.9.99rc74"
    server.publish(Release("0.9.99rc76", 50, verdict=503))
    [warning] = SystemService(kernel).release(None).warnings
    assert "couldn't ask whether 0.9.99rc76 passed its tests" in warning


# --- the automatic update keeps its own path and its reason ----------------------------------------------------------


def looked(server, tmp_path, running):
    """One look of the automatic updater on Dev in hz `running`."""
    source = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    settings = Settings(update_channel="dev", cache_dir=tmp_path)
    kernel = SimpleNamespace(settings=settings, resolve={ReleaseSource: source}.__getitem__)
    return check_early_core(kernel, settings, datetime.now(UTC), running, Plan(), get_logger("update"))


def test_the_automatic_update_holds_the_failed_one_with_its_reason_and_never_announces_it(server, tmp_path):
    check = looked(server, tmp_path, "0.9.99rc74")
    assert (check.core, check.held) == (None, "0.9.99rc75")
    assert check.reason == "Release candidate 0.9.99rc75 waits: it has not passed its acceptance tests yet."
    assert ReleaseCache(tmp_path).newer_than("0.9.99rc74", "dev") is None


def test_the_automatic_update_takes_the_older_one_that_passed_and_hz_names_that_one(server, tmp_path):
    check = looked(server, tmp_path, "0.9.99rc73")
    assert (check.core, check.held) == ("0.9.99rc74", "0.9.99rc75")
    assert ReleaseCache(tmp_path).newer_than("0.9.99rc73", "dev") == "0.9.99rc74"


def test_looking_every_minute_asks_no_more_for_the_hints_than_every_few_minutes(server, tmp_path):
    looked(server, tmp_path, "0.9.99rc74")
    first = len(server.asked)
    looked(server, tmp_path, "0.9.99rc74")
    assert len(server.asked) - first < first
    assert timedelta(0) <= datetime.now(UTC) - ReleaseCache(tmp_path).checked_at < timedelta(minutes=1)
