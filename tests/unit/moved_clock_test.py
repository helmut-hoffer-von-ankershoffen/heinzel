"""scripts/moved_clock.py names the tests that will fail on another day, in one issue, and never blocks anything."""

import contextlib
import json
import platform
from pathlib import Path
from types import SimpleNamespace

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


def test_only_a_changed_data_file_with_a_date_is_a_dated_sample(clock, monkeypatch, tmp_path):
    files = {
        "tests/fixtures/file.json": '{"now": "2026-12-22T13:00:00Z"}',
        "tests/fixtures/plain.json": '{"version": "0.9.99", "id": "2026-1"}',
        "tests/unit/a_test.py": "2026-12-22",
        "scripts/moved_clock.py": "the check itself",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    asked = []

    def run(command, **_):
        asked.append(command)
        return SimpleNamespace(stdout="\0".join([*files, ""]))

    monkeypatch.setattr(clock.subprocess, "run", run)
    assert clock.dated("abc", tmp_path) == ["tests/fixtures/file.json", "scripts/moved_clock.py"]
    assert "abc...HEAD" in asked[0]


FOUND = [{"days": days, "level": "unit", "found": found} for days, found in ((400, ["a::x", "b::y"]), (2, ["a::x"]))]


@pytest.mark.parametrize(
    ("results", "open_", "done"),
    [
        (FOUND, [], ["list", "create"]),
        (FOUND, [("mine", True, 7)], ["list", "edit 7"]),
        (FOUND, [("mine", False, 8)], ["list", "create"]),  # a person's issue of that name is theirs
        ([{"days": 2, "level": "unit", "found": []}], [("mine", True, 7), ("other", True, 9)], ["list", "close 7"]),
        ([{"days": 2, "level": "unit", "found": []}], [], ["list"]),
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


@pytest.mark.parametrize(("event", "code"), [("pull_request", 0), ("schedule", 1)])
def test_a_broken_check_is_red_only_where_nothing_waits_for_it(clock, monkeypatch, capsys, event, code):
    def broken(*_):
        raise clock.ClockError("no clock")  # noqa: EM101, TRY003

    monkeypatch.setattr(clock, "run", broken)
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    assert clock.main(["run", "2", "unit"]) == code
    assert "no clock" in capsys.readouterr().err


def test_the_daily_run_covers_both_levels_and_three_distances_and_only_it_writes_the_issue():
    triggers = WORKFLOW[True]  # YAML reads the key `on` as a truth value
    assert set(triggers) == {"schedule", "workflow_dispatch", "pull_request"}
    assert triggers["pull_request"]["paths"][:2] == ["tests/**", "!tests/**/*.py"]
    assert JOBS["clock"]["strategy"]["matrix"] == {"days": [2, 40, 400], "level": ["unit", "integration"]}
    assert "github.event_name != 'pull_request'" in JOBS["report"]["if"]
    assert "github.ref == 'refs/heads/main'" in JOBS["report"]["if"]
    writers = [name for name, job in JOBS.items() if "write" in job["permissions"].values()]
    assert writers == ["report"]
    assert JOBS["report"]["permissions"] == {"contents": "read", "issues": "write"}
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "moved-clock" not in ci
    assert "moved_clock" not in ci
