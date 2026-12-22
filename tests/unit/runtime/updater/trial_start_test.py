"""A slow trial start is not a broken one (ADR 0116): what counts is the trial's own progress, not the wall clock.

0.9.99rc33 was refused for good on a busy Mac: it starts in 17 seconds there, and took 114 and 230 seconds at
background priority with a load of 45, where a trial had 90. These trials run on a clock and a process of their own.
"""

import signal

import pytest

from heinzel._testing_fakes import FakeClock
from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater import _trial
from heinzel.modules.system.updater._trial import private_lines, put_back_message, trial_reason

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


def test_the_kept_lines_are_the_last_ones_short_and_without_anything_private():
    secret = "xoxb-" + "1234567890-" * 2 + "AbCdEfGhIjKlMnOpQrSt"
    home = "/Users/somebody"
    text = "\n".join(
        [
            *(f"line {n}" for n in range(40)),
            f'  File "{home}/.local/share/uv/tools/heinzel/lib/site-packages/heinzel/heads/_serve.py", line 7',
            "    ^^^^^^^^^^^^",
            f"token = {secret}",
            f"cannot open {home}/Documents/letter to a friend.txt for somebody@example.org",
            "GET https://user:hunter2@example.org/api/things?key=abc#token=def failed",
            "  Input should be a valid integer [type=int_parsing, input_value='my own words', input_type=str]",
            "x" * 500,
        ]
    )
    lines = private_lines(text)
    assert len(lines) == 6
    assert lines[0] == 'File "_serve.py", line 7'
    said = "\n".join(lines)
    for private in (secret, "somebody", "Documents", "hunter2", "key=abc", "token=def", "my own words", "example.org/"):
        assert private not in said
    assert max(map(len, lines)) <= 200
    assert private_lines("") == []


def test_of_a_boxed_traceback_the_calls_and_the_error_are_kept_not_the_box():
    """As hz itself prints one, 80 columns wide: a path breaks where the box ends."""

    def boxed(text):
        return f"\u2502 {text:<76} \u2502"

    text = "\n".join(
        [
            "\u256d" + "\u2500" * 30 + " Traceback (most recent call last) " + "\u2500" * 13 + "\u256e",
            boxed("/Users/somebody/.local/share/uv/tools/heinzel/lib/python3.15/site-packages/h"),
            boxed("einzel/heads/web/_serve.py:322 in <module>"),
            boxed(""),
            boxed("  321 "),
            boxed("\u2771 322 raise RuntimeError(f'cannot open /Users/somebody/Documents/lett"),
            boxed("  er-to-a-friend.txt')"),
            "\u2570" + "\u2500" * 78 + "\u256f",
            "RuntimeError: cannot open /Users/somebody/Documents/letter-to-a-friend.txt",
        ]
    )
    assert private_lines(text) == ["_serve.py:322 in <module>", "RuntimeError: cannot open a file"]


BACK = "hz 1.0.0 and its plugins were put back as they were and keep running."


def test_the_message_says_why_in_one_plain_sentence():
    ended = TrialStart(outcome="ended", exit_code=3, seconds=12.2)
    assert put_back_message("1.0.0", None, ("9.9.9", ended)) == (
        "hz 9.9.9 was installed but didn't start: hz 9.9.9 ended by itself with exit code 3 after 12 seconds. "
        f"{BACK} That update won't be tried again; a newer one will."
    )
    slow = TrialStart(outcome="slow", seconds=601, cpu_seconds=41, load=47.2, cores=12)
    assert put_back_message("1.0.0", None, ("9.9.9", slow)) == (
        "hz 9.9.9 was installed but didn't finish starting: hz 9.9.9 was still starting after 10 minutes (it had 41 "
        f"seconds of processor time, load 47.2 on 12 cores). {BACK}"
    )


def test_every_outcome_has_its_words():
    outcomes = ["ended", "wrong-answer", "missing", "stopped", "slow", "stalled", "unprepared"]
    said = [trial_reason("9.9.9", TrialStart(outcome=outcome, seconds=130.0)) for outcome in outcomes]
    assert len(set(said)) == len(outcomes)
    assert all(line.startswith("hz 9.9.9 ") and not line.endswith(".") for line in said)
