"""scripts/moved_clock.py names the tests that will fail on another day, in one issue, and never blocks anything."""

import contextlib
import json
import platform
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/moved-clock.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]


@pytest.fixture
def clock(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import moved_clock

    monkeypatch.setattr(moved_clock, "REPORTS", tmp_path / "reports")
    return moved_clock


def test_only_a_test_that_fails_twice_later_and_passes_today_is_a_finding(clock, monkeypatch):
    asked, now = [], ["today"]

    @contextlib.contextmanager
    def moved(days):
        now.append(f"in {days} days")
        yield
        now.pop()

    failures = {
        "40-unit-moved": ["a::dated", "a::flaky", "a::broken", "b::known[1]"],
        "40-unit-again": ["a::dated", "a::broken", "b::known[1]"],
        "40-unit-today": ["a::broken"],
    }

    def pytest_(level, name, tests=None):
        asked.append((now[-1], level, tests))
        return failures[name]

    monkeypatch.setattr(clock, "moved", moved)
    monkeypatch.setattr(clock, "pytest", pytest_)
    monkeypatch.setitem(clock.KNOWN, "b::known", "a process's birth")
    assert clock.run(40, "unit") == {
        "days": 40,
        "level": "unit",
        "found": ["a::dated"],
        "known": ["b::known[1]"],
        "also_today": ["a::broken"],
    }
    assert asked == [
        ("in 40 days", "unit", None),
        ("in 40 days", "unit", failures["40-unit-moved"]),
        ("today", "unit", failures["40-unit-again"]),
    ]


def test_what_a_test_downloads_is_fetched_before_the_clock_moves(clock, monkeypatch):
    done = []

    @contextlib.contextmanager
    def moved(days):
        done.append(f"{days} days later")
        yield

    def pytest_(_level, name, tests=None, *options):
        done.append((name, tests, *options))
        return []

    monkeypatch.setattr(clock, "moved", moved)
    monkeypatch.setattr(clock, "pytest", pytest_)
    clock.run(400, "integration")
    fetched = ("400-integration-fetched", clock.FETCHED["integration"], "--setup-only")
    assert done == [fetched, "400 days later", ("400-integration-moved", None)]


def test_what_is_fetched_is_the_setup_of_a_test_that_downloads(clock):
    for test in clock.FETCHED["integration"]:
        file, _, name = test.partition("::")
        text = (ROOT / file).read_text(encoding="utf-8")
        assert re.search(rf"^def {name}\(newer_release\b", text, re.MULTILINE), name
        assert re.search(r"^def newer_release\(.*\bpython_downloads\b", text, re.MULTILINE), "it fetches nothing"


@pytest.mark.parametrize(("system", "disposable"), [("Linux", ""), ("Darwin", "1")])
def test_the_clock_of_a_persons_machine_is_never_moved(clock, monkeypatch, system, disposable):
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setenv("HZ_DISPOSABLE_CLOCK", disposable)
    monkeypatch.setattr(clock.subprocess, "run", lambda *_a, **_k: pytest.fail("nothing may be started"))
    with pytest.raises(clock.ClockError, match="only on a disposable Linux runner"), clock.moved(2):
        pytest.fail("the clock moved")


@pytest.mark.parametrize(
    ("later", "moved"),
    [((1000 + 2 * 86400, 100), True), ((1000, 100), False), ((1000 + 2 * 86400, 172900), False)],
    ids=["moved", "clock-stands", "file-times-stand"],
)
def test_a_clock_that_did_not_move_is_no_answer_and_is_always_put_back(clock, monkeypatch, tmp_path, later, moved):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setenv("HZ_DISPOSABLE_CLOCK", "1")
    library = tmp_path / "library.so"
    library.touch()
    monkeypatch.setattr(clock, "LIBRARY", library)
    looks = iter([(1000, 100), later])
    monkeypatch.setattr(clock, "_clock", lambda: next(looks))
    done = []
    monkeypatch.setattr(clock, "_root", lambda *command, text=None: done.append((command[0], text)))
    with (
        contextlib.nullcontext() if moved else pytest.raises(clock.ClockError, match="the clock moved by"),
        clock.moved(2),
    ):
        assert done == [("tee", "172800\n"), ("tee", f"{library}\n")]
        done.append("ran")
    assert ("ran" in done) is moved
    assert done[-1] == ("rm", None)


def _six(found=None):
    """One result of each daily run; `found` names what a run found."""
    pairs = [(days, level) for days in (2, 40, 400) for level in ("unit", "integration")]
    return [{"days": days, "level": level, "found": (found or {}).get((days, level), [])} for days, level in pairs]


FOUND = _six({(400, "unit"): ["a::x", "b::y"], (2, "unit"): ["a::x"]})


@pytest.mark.parametrize(
    ("results", "open_", "done"),
    [
        (FOUND, [], ["list", "create"]),
        (FOUND, [("mine", True, 7)], ["list", "edit 7"]),
        (FOUND, [("mine", False, 8)], ["list", "create"]),  # a person's issue of that name is theirs
        (_six(), [("mine", True, 7), ("other", True, 9)], ["list", "close 7"]),
        (_six(), [], ["list"]),
    ],
)
def test_there_is_one_issue_while_a_test_is_found_and_none_otherwise(clock, monkeypatch, results, open_, done):
    calls, texts = [], []
    listed = [
        {"number": number, "title": clock.TITLE if name == "mine" else "x", "author": {"is_bot": bot}}
        for name, bot, number in open_
    ]

    def gh(*arguments, text=None):
        calls.append(" ".join([arguments[1], *(part for part in arguments[2:3] if part.isdigit())]))
        texts.append(text)
        return json.dumps(listed) if arguments[1] == "list" else "https://github.com/o/r/issues/12\n"

    monkeypatch.setattr(clock, "gh", gh)
    clock.report(results)
    assert calls == done
    if results is FOUND:
        assert "- `a::x`: in 2, 400 days\n- `b::y`: in 400 days\n" in texts[-1]


@pytest.mark.parametrize("results", [_six()[:5], _six()[1:], [*_six()[:5], _six()[0]], [*_six(), _six()[0]], []])
def test_a_missing_run_never_closes_or_changes_the_issue(clock, monkeypatch, results):
    monkeypatch.setattr(clock, "gh", lambda *_a, **_k: pytest.fail("GitHub may not be asked"))
    with pytest.raises(clock.ClockError, match="one result of each of the 6 runs is needed"):
        clock.report(results)


def test_a_long_list_fits_into_an_issue_and_says_how_many_are_left_out(clock):
    many = [f"tests/unit/some/folder/some_test.py::test_{number:04}_{'x' * 90}" for number in range(2000)]
    text = clock.body(_six({(2, "unit"): many}))
    assert len(text) < 65_536
    shown = text.count("- `")
    assert shown > 100
    assert f"- and {2000 - shown} more, 2000 in all\n" in text
    assert text.endswith(f"{clock.WHAT_TO_DO}\n")


def test_what_is_known_is_one_test_that_exists_never_a_whole_file(clock):
    for name in clock.KNOWN:
        file, _, test = name.partition("::")
        assert f"def {test}(" in (ROOT / file).read_text(encoding="utf-8"), name
    file = next(iter(clock.KNOWN)).partition("::")[0]
    assert not clock.known(f"{file}::test_a_new_one")
    assert not clock.known(f"{next(iter(clock.KNOWN))}_and_more")


def test_a_broken_check_is_red_and_says_why(clock, monkeypatch, capsys):
    def broken(*_):
        raise clock.ClockError("no clock")  # noqa: EM101, TRY003

    monkeypatch.setattr(clock, "run", broken)
    assert clock.main(["run", "2", "unit"]) == 1
    assert "::error::no clock" in capsys.readouterr().err


def test_the_daily_run_covers_both_levels_and_three_distances_and_never_runs_on_a_pull_request(clock):
    triggers = WORKFLOW[True]  # YAML reads the key `on` as a truth value
    assert set(triggers) == {"schedule", "workflow_dispatch"}  # the queue waits for every check on a pull request
    assert set(JOBS) == {"clock", "report"}
    assert JOBS["clock"]["strategy"]["matrix"] == {"days": list(clock.DAYS), "level": list(clock.LEVELS)}
    upload = next(step for step in JOBS["clock"]["steps"] if "upload-artifact" in step.get("uses", ""))
    assert upload["with"]["if-no-files-found"] == "error"
    assert JOBS["report"]["needs"] == "clock"
    assert "always()" not in JOBS["report"]["if"]
    assert "github.ref == 'refs/heads/main'" in JOBS["report"]["if"]
    writers = [name for name, job in JOBS.items() if "write" in job["permissions"].values()]
    assert writers == ["report"]
    assert JOBS["report"]["permissions"] == {"contents": "read", "issues": "write"}
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "moved-clock" not in ci
    assert "moved_clock" not in ci
