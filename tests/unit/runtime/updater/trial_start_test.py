"""A slow trial start is not a broken one (ADR 0116): what counts is the trial's own progress, not the wall clock.

0.9.99rc33 was refused for good on a busy Mac: it starts in 17 seconds there, and took 114 and 230 seconds at
background priority with a load of 45, where a trial had 90. These trials run on a clock and a process of their own.
"""

import signal
from typing import get_args

import pytest

from heinzel._testing_fakes import FakeClock, fake_installer
from heinzel.modules.system._trial_start import TrialOutcome, TrialStart
from heinzel.modules.system.updater import _trial
from heinzel.modules.system.updater._announced import Announcement
from heinzel.modules.system.updater._trial import known_failure, put_back_message, trial_reason

pytestmark = pytest.mark.unit
LINK = "http://127.0.0.1:4711/#token=t"


class Child:
    """A trial's process on a fake clock: ready or over at a time, using CPU time until `busy_until`."""

    pid, stdout = 4711, None

    def __init__(self, clock, *, over_at=None, code=0, busy_until=float("inf"), share=0.1):
        self.clock, self.over_at, self.code, self.busy_until, self.share = clock, over_at, code, busy_until, share

    def poll(self):
        return self.code if self.over_at is not None and self.clock.monotonic() >= self.over_at else None

    def used(self, _pid):
        return self.share * min(self.clock.monotonic(), self.busy_until)


def verdict(monkeypatch, *, ready_at=None, answers=lambda _now: True, used=None, **process):
    clock = FakeClock()
    child = Child(clock, **process)
    monkeypatch.setattr(_trial, "cpu_seconds", used or child.used)
    monkeypatch.setattr(_trial, "_answer", lambda _line, _version: answers(clock.monotonic()))
    watch = _trial._Watch(child, "9.9.9", clock, _trial.END_SECONDS, _trial.STALL_SECONDS)
    sleep = clock.sleep

    def slept(seconds):
        sleep(seconds)
        if ready_at is not None and clock.monotonic() >= ready_at:
            watch._link = LINK

    clock.sleep = slept
    return watch.verdict(), round(clock.monotonic())


@pytest.mark.parametrize("seconds", [17, 114, 230, 590])
def test_a_start_that_makes_progress_is_waited_for(monkeypatch, seconds):
    (outcome, code), took = verdict(monkeypatch, ready_at=seconds)
    assert (outcome, code) == ("started", None)
    assert took == pytest.approx(seconds, abs=1)


def test_a_start_that_only_crawls_is_waited_for_as_well(monkeypatch):
    """Two hundredths of a CPU second in each look: little of a busy computer, and still progress."""
    assert verdict(monkeypatch, ready_at=500, share=0.01)[0] == ("started", None)


def test_one_that_still_runs_at_the_end_is_slow_and_not_broken(monkeypatch):
    (outcome, _), took = verdict(monkeypatch)
    assert (outcome, took) == ("slow", 600)
    assert TrialStart(outcome=outcome).broken is False


def test_one_without_progress_is_given_up_early_and_not_broken(monkeypatch):
    (outcome, _), took = verdict(monkeypatch, busy_until=50)
    assert outcome == "stalled"
    assert took == pytest.approx(50 + 120, abs=3)
    assert TrialStart(outcome=outcome).broken is False


def test_a_child_that_ended_is_no_lasting_progress(monkeypatch):
    """Its processor time is gone from the sum with it, once; after that nothing moves."""
    clock_used = iter([5.0, 10.0, 15.0] + [2.0] * 1000)
    (outcome, _), took = verdict(monkeypatch, used=lambda _pid: next(clock_used))
    assert outcome == "stalled"
    assert took == pytest.approx(126, abs=4)


def test_a_system_that_does_not_say_the_cpu_time_is_no_stall(monkeypatch):
    assert verdict(monkeypatch, ready_at=400, used=lambda _pid: None)[0] == ("started", None)


@pytest.mark.parametrize(
    ("code", "outcome", "broken"),
    [
        (3, "ended", True),
        (0, "ended", True),
        (-signal.SIGSEGV, "ended", True),
        (-signal.SIGABRT, "ended", True),
        (-signal.SIGKILL, "stopped", False),  # a system short of memory
        (-signal.SIGTERM, "stopped", False),  # a log-out or a shutdown
    ],
)
def test_one_that_is_over_is_broken_unless_somebody_else_stopped_it(monkeypatch, code, outcome, broken):
    (found, exit_code), took = verdict(monkeypatch, over_at=12, code=code)
    assert (found, exit_code, took) == (outcome, code, 12)
    assert TrialStart(outcome=found).broken is broken


def test_a_server_that_is_slow_to_answer_is_asked_again_and_a_wrong_answer_is_broken(monkeypatch):
    late = verdict(monkeypatch, ready_at=20, answers=lambda now: True if now > 60 else None)
    assert (late[0][0], late[1]) == ("started", 60)
    assert verdict(monkeypatch, ready_at=20, answers=lambda _now: False)[0] == ("wrong-answer", None)


def test_the_configuration_is_copied_without_the_state_it_shares_a_folder_with(tmp_path):
    """23 681 receipts were copied for each trial on a Mac, where both are one folder by default."""
    config = tmp_path / "hz"
    for name in ("config.toml", ".config.toml.lock", "plugins.jsonl", "receipts/1.json", "web/auto-update.json"):
        (config / name).parent.mkdir(parents=True, exist_ok=True)
        (config / name).write_text(name)
    for name in ("skills/mine/SKILL.md", "workflows/daily.toml"):
        (config / name).parent.mkdir(parents=True, exist_ok=True)
        (config / name).write_text(name)

    def copied(target, shared):
        env = _trial.trial_environment(tmp_path / target, {"PATH": "/bin"}, config, shared)
        copy = tmp_path / target / "config"
        assert env["HZ_CONFIG_HOME"] == str(copy)
        return sorted(str(path.relative_to(copy)) for path in copy.rglob("*") if path.is_file())

    assert copied("shared", (config, tmp_path / "cache")) == [
        "config.toml",
        "skills/mine/SKILL.md",
        "workflows/daily.toml",
    ]
    assert len(copied("own", (tmp_path / "state",))) == 7  # a folder of its own holds nothing but configuration


PRIVATE = [
    "cannot open /Users/anna/My Clients/Bank GmbH/offer 12.pdf",
    "'my private calendar name' is not a calendar",
    "password hunter2",
    "1 validation error for Settings\nspaces\n  Not a list [input_value=['on the divorce of Anna'], input_type=list]",
    "-----END KEY-----\nc2hvcnQ=",
    "Anna: see /Users/anna/heinzel/diary.py\nLetterError: to a friend",
]


@pytest.mark.parametrize("words", PRIVATE)
def test_of_what_an_error_says_nothing_is_kept_only_its_type_and_place(tmp_path, words):
    package = tmp_path / "heinzel"
    (package / "heads" / "web").mkdir(parents=True)
    for name in ("heads/_compose.py", "heads/web/__init__.py", "heads/web/_serve.py"):
        (package / name).touch()
    text = (
        f"starting with {words}\n"
        "Traceback (most recent call last):\n"
        '  File "/Users/anna/My Tools/lib/site-packages/typer/main.py", line 12, in __call__\n'
        "    return get_command(self)(*args, **kwargs)\n"
        '  File "/Users/anna/My Tools/lib/site-packages/heinzel/heads/_compose.py", line 241, in ui\n'
        '  File "/Users/anna/My Tools/lib/site-packages/heinzel/heads/web/__init__.py", line 58, in <module>\n'
        '  File "/Users/anna/My Tools/lib/site-packages/heinzel/heads/web/_serve.py", line 322, in <module>\n'
        f"    raise RuntimeError({words!r})\n"
        "    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n"
        '  File "/Users/anna/heinzel/letters to a friend.py", line 3, in anna\n'
        '  File "/Users/anna/heinzel/diary.py", line 7, in anna\n'
        f"pydantic_core._pydantic_core.ValidationError: {words}\n"
        f"{words}\n"
    )
    assert known_failure(text.splitlines(keepends=True), package) == (
        "ValidationError",
        ["heinzel.heads._compose:241", "heinzel.heads.web:58", "heinzel.heads.web._serve:322"],
    )
    assert known_failure([f"{words}\n"], package) == (None, [])  # without a traceback nothing is known


def test_of_several_errors_the_last_one_counts_and_the_system_s_come_with_their_code():
    text = """Traceback (most recent call last):
  File "/x/site-packages/heinzel/kernel/_boot.py", line 12, in boot
KeyError: 'anna'

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/x/site-packages/heinzel/modules/system/updater/_trial.py", line 7, in here
OSError: [Errno 28] No space left on device: '/Users/anna/x'
"""
    assert known_failure(text.splitlines(keepends=True)) == (
        "OSError ENOSPC",
        ["heinzel.modules.system.updater._trial:7"],
    )


def test_a_trial_that_fails_itself_says_the_type_and_the_place():
    def broken(_version):
        return _trial.trial_environment(None, {}, None)  # a mistake in the trial's own code

    tried = _trial.tried_start(broken, "9.9.9")
    assert (tried.trial.outcome, tried.trial.broken, tried.trial.error, tried.ends) == (
        "unprepared",
        False,
        "TypeError",
        None,
    )
    assert tried.trial.where[-1].startswith("heinzel.modules.system.updater._trial:")

    def ending(_version):
        raise KeyboardInterrupt

    assert isinstance(_trial.tried_start(ending, "9.9.9").ends, KeyboardInterrupt)


BACK = "hz 1.0.0 and its plugins were put back as they were and keep running."


def test_the_message_says_why_in_one_plain_sentence():
    ended = TrialStart(
        outcome="ended", exit_code=1, seconds=12.2, error="RuntimeError", where=["heinzel.heads.web._serve:322"]
    )
    assert put_back_message("1.0.0", None, ("9.9.9", ended)) == (
        "hz 9.9.9 was installed but didn't start: hz 9.9.9 ended by itself with exit code 1 after 12 seconds "
        "(RuntimeError in heinzel.heads.web._serve, line 322). "
        f"{BACK} That update won't be tried again; a newer one will."
    )
    slow = TrialStart(outcome="slow", seconds=601, cpu_seconds=41, load=47.2, cores=12)
    assert put_back_message("1.0.0", None, ("9.9.9", slow)) == (
        "hz 9.9.9 was installed but didn't finish starting: hz 9.9.9 was still starting after 10 minutes (it had 41 "
        f"seconds of processor time, load 47.2 on 12 cores). {BACK}"
    )


def test_an_end_for_a_wrong_setting_is_said_in_words():
    trial = TrialStart(outcome="ended", exit_code=78, seconds=1.0)
    assert trial_reason("9.9.9", trial) == (
        "hz 9.9.9 ended by itself with exit code 78, which means a setting it can't use, after 1 second"
    )


def test_every_outcome_has_its_words():
    outcomes = ["ended", "wrong-answer", "missing", "stopped", "starved", "slow", "stalled", "unprepared"]
    said = [trial_reason("9.9.9", TrialStart(outcome=outcome, seconds=130.0)) for outcome in outcomes]
    assert len(set(said)) == len(outcomes)
    assert all(line.startswith("hz 9.9.9 ") and not line.endswith(".") for line in said)


@pytest.mark.parametrize("outcome", get_args(TrialOutcome))
def test_the_fake_installer_of_the_browser_test_takes_every_answer_a_trial_gives(tmp_path, outcome):
    """Only the end-to-end test of an automatic update uses it, in a lane of its own that no focused run includes."""
    news, trial = Announcement(core="99.0.0", plugins={}), TrialStart(outcome=outcome)
    install = fake_installer(tmp_path / "applied")
    result = install(object(), news, folder=tmp_path, trial=lambda _version: trial)
    assert (result.updated, result.restored) == (outcome == "started", outcome != "started")
    assert result.refused is trial.broken
    assert result.trial == trial
    assert (tmp_path / "applied").read_text() == "fake update applied: 99.0.0 {}\n"
