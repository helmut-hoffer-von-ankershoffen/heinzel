"""heinzel.testing's test-suite policy: one level per test, fastest level first, each with its level's timeout."""

import ast
import os
import re
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.testing import (
    CATEGORIES,
    OWN_DIRECTORIES,
    TIMEOUTS,
    _limits,
    account_home,
    hz_isolation,
    isolate_home,
    process_hang,
    pytest_collection_modifyitems,
    reaching_home,
    scaled,
    timeout_scale,
)
from heinzel.testing._definition import definition
from heinzel.testing._limits import BUDGET, CLOSE, PARALLEL, REFUSED, UNIT_HANG, _Clock, _counted, _over

pytestmark = pytest.mark.unit

GIT = ("git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null")

REPO = Path(__file__).resolve().parents[2]
MARKERS = [f"{level}: description" for level in CATEGORIES]


@dataclass
class FakeItem:
    nodeid: str
    markers: dict[str, pytest.Mark] = field(default_factory=dict)
    stash: pytest.Stash = field(default_factory=pytest.Stash)

    def get_closest_marker(self, name: str) -> pytest.Mark | None:
        return self.markers.get(name)

    def add_marker(self, marker: pytest.MarkDecorator, append: bool = True) -> None:
        self.markers[marker.name] = marker.mark


def item(nodeid: str, *levels: str, timeout: int | None = None) -> FakeItem:
    markers = {level: getattr(pytest.mark, level).mark for level in levels}
    if timeout is not None:
        markers["timeout"] = pytest.mark.timeout(timeout).mark
    return FakeItem(nodeid, markers)


def config(markers: list[str], *, timeout_plugin: bool = True) -> pytest.Config:
    plugins = SimpleNamespace(hasplugin=lambda name: timeout_plugin and name == "timeout")
    return SimpleNamespace(getini=lambda name: markers if name == "markers" else [], pluginmanager=plugins)  # type: ignore[return-value]


def test_orders_tests_by_level_and_gives_each_its_timeout_unless_set():
    items = [
        item("e", "e2e"),
        item("i", "integration", timeout=60),  # unscaled: the marker under test
        item("u", "unit"),
    ]
    pytest_collection_modifyitems(config(MARKERS), items)  # type: ignore[arg-type]
    assert [i.nodeid for i in items] == ["u", "i", "e"]
    assert [i.markers["timeout"].args[0] for i in items] == [
        scaled(UNIT_HANG),
        scaled(60),
        scaled(TIMEOUTS["e2e"]),
    ]
    assert [i.stash.get(BUDGET, None) for i in items] == [scaled(TIMEOUTS["unit"]), scaled(60), None]
    assert [i.stash.get(PARALLEL, None) for i in items] == [False, True, None]


@pytest.mark.parametrize(("own", "hang"), [(2, 60), (30, 60), (120, 120)])
@pytest.mark.parametrize("level", ["unit", "integration"])
def test_a_tests_own_timeout_is_its_budget_and_a_hang_ends_no_earlier_than_the_limit(level, own, hang):
    marked = item("t", level, timeout=own)
    pytest_collection_modifyitems(config(MARKERS), [marked])  # type: ignore[arg-type]
    assert marked.stash[BUDGET] == scaled(own)
    assert marked.markers["timeout"].args[0] == scaled(hang)


@pytest.mark.parametrize(
    ("level", "wall", "cpu", "counted", "over"),
    [
        ("unit", 3, 20, 20, 20),  # a unit test has nothing to run side by side
        ("integration", 6, 20, 6, 6),  # four processes at once: 20 s of CPU time in 6 s
        ("integration", 20, 18, 18, 20),  # really slow
        ("integration", 40, 4, 4, 40),  # it waited or the machine stalled: repeated, not failed
    ],
)
def test_processes_side_by_side_are_not_slow(level, wall, cpu, counted, over):
    marked = item("t", level)
    pytest_collection_modifyitems(config(MARKERS), [marked])  # type: ignore[arg-type]
    assert (_counted(marked, wall, cpu), _over(marked, wall, cpu)) == (counted, over)


def test_cpu_time_of_a_thread_or_child_from_before_the_test_is_not_certainly_its_own():
    clock = _Clock()

    def burn():
        end = time.thread_time() + 0.1
        while time.thread_time() < end:
            pass

    thread = threading.Thread(target=burn)
    thread.start()
    thread.join()
    clock.children_start -= 7  # a child that used 7 s has been waited for
    assert clock.certain_cpu(threads=False, children=False) > 7.1
    assert 0.1 <= clock.certain_cpu(threads=False, children=True) < 7
    assert 7 <= clock.certain_cpu(threads=True, children=False) < clock.cpu - 0.05


def test_a_timeout_switched_off_stays_off():
    marked = item("u", "unit")
    marked.markers["timeout"] = pytest.mark.timeout(0).mark
    pytest_collection_modifyitems(config(MARKERS), [marked])  # type: ignore[arg-type]
    assert marked.markers["timeout"] == pytest.mark.timeout(0).mark
    assert BUDGET not in marked.stash


@pytest.mark.parametrize("level", ["unit", "integration", "e2e"])
def test_a_marker_of_only_options_gets_the_limit_of_the_level(level):
    """Else pytest-timeout's 15 s on the clock end a compiler that a busy Mac slows down (24 Dec)."""
    plain, marked = item("p", level), item("m", level)
    marked.markers["timeout"] = pytest.mark.timeout(func_only=True).mark
    pytest_collection_modifyitems(config(MARKERS), [plain, marked])  # type: ignore[arg-type]
    assert marked.markers["timeout"].args == plain.markers["timeout"].args
    assert marked.markers["timeout"].kwargs == {"func_only": True}
    assert marked.stash.get(BUDGET, None) == plain.stash.get(BUDGET, None)


def test_a_scaled_timeout_keeps_the_markers_other_options(monkeypatch):
    monkeypatch.setattr("heinzel.testing.timeout_scale", lambda: 2)
    marked = FakeItem("i", {"integration": pytest.mark.integration.mark})
    marked.markers["timeout"] = pytest.mark.timeout(15, func_only=True).mark
    pytest_collection_modifyitems(config(MARKERS), [marked])  # type: ignore[arg-type]
    assert marked.stash[BUDGET] == scaled(15)
    assert (marked.markers["timeout"].args, marked.markers["timeout"].kwargs) == ((120,), {"func_only": True})


def test_refuses_tests_without_exactly_one_level():
    items = [item("none"), item("two", "unit", "e2e"), item("ok", "unit")]
    with pytest.raises(pytest.UsageError, match=r"none\n  two$"):
        pytest_collection_modifyitems(config(MARKERS), items)  # type: ignore[arg-type]


def test_leaves_projects_alone_that_dont_declare_the_levels():
    items = [item("b"), item("a", "e2e")]
    pytest_collection_modifyitems(config(["slow: something else"]), items)  # type: ignore[arg-type]
    assert [i.nodeid for i in items] == ["b", "a"]
    assert all("timeout" not in i.markers for i in items)


def test_sets_no_timeout_without_pytest_timeout():
    items = [item("u", "unit")]
    pytest_collection_modifyitems(config(MARKERS, timeout_plugin=False), items)  # type: ignore[arg-type]
    assert "timeout" not in items[0].markers


@pytest.mark.parametrize(
    ("changes", "refused"),
    [
        ({}, True),
        ({"new": False}, False),  # as on main: named only
        ({"asked": False}, False),  # a plugin's project
        ({"hosted": "true"}, False),
        ({"covered": object()}, False),  # coverage costs time of its own
        ({"function": None}, False),
    ],
)
def test_only_a_new_or_changed_test_on_a_persons_machine_must_be_cheap(monkeypatch, tmp_path, changes, refused):
    facts = {"new": True, "asked": True, "hosted": "", "covered": None, "function": "test_it"} | changes
    monkeypatch.setenv("CI", facts["hosted"])
    coverage = SimpleNamespace(Coverage=SimpleNamespace(current=lambda: facts["covered"]))
    monkeypatch.setitem(sys.modules, "coverage", coverage)
    monkeypatch.setattr(_limits, "_new_or_changed", lambda *_: facts["new"])
    config = SimpleNamespace(getini=lambda name: facts["asked"], rootpath=tmp_path)
    test = SimpleNamespace(config=config, path=tmp_path / "a_test.py", cls=None, originalname=facts["function"])
    assert _limits._must_be_cheap(test) is refused  # type: ignore[arg-type]


COSTLY = """
STEPS = [1, 2]
OTHER = 3

@pytest.fixture(autouse=True)
def guard():
    yield 1

@pytest.fixture
def case():
    return helper(4)

def helper(size):
    return size

@pytest.mark.parametrize("step", STEPS)
def test_costly(case, step):
    assert case

def test_beside():
    assert OTHER

class TestGroup:
    def test_inside(self):
        assert OTHER
"""


@pytest.mark.parametrize(
    ("old", "new", "same"),
    [
        ("assert case", "assert case  # why", True),
        ("def test_costly(case, step):", 'def test_costly(\n    case,\n    step,\n):\n    """Said."""', True),
        ("OTHER = 3", "OTHER = 5", True),  # not used by it
        ("def test_beside():", "def test_new():\n    pass\n\ndef test_beside():", True),
        ("assert case", "assert case\n    assert step", False),
        ("STEPS = [1, 2]", "STEPS = [1, 2, 3]", False),  # one more case
        ('("step", STEPS)', '("step", [9])', False),
        ("return helper(4)", "return helper(40)", False),
        ("return size", "return size * 2", False),
        ("yield 1", "yield 2", False),  # a fixture it gets without asking
    ],
)
def test_a_test_is_the_same_until_something_it_runs_in_its_file_changes(old, new, same):
    assert COSTLY.count(old) == 1
    before, after = (definition(text, "test_costly") for text in (COSTLY, COSTLY.replace(old, new)))
    assert before
    assert (before == after) is same


def test_a_test_class_counts_as_one_and_what_is_not_there_as_nothing():
    changed = COSTLY.replace("OTHER = 3", "OTHER = 5")
    assert definition(COSTLY, "TestGroup") != definition(changed, "TestGroup")
    assert definition(COSTLY, "test_inside") == definition("def (", "test_costly") == frozenset()


def test_a_test_from_main_stays_known_when_its_file_is_edited_or_moved(tmp_path, monkeypatch):
    def git(*arguments):
        subprocess.run([*GIT, *arguments], cwd=tmp_path, check=True, capture_output=True, timeout=process_hang())

    file, other = tmp_path / "a_test.py", tmp_path / "folder" / "b_test.py"
    file.write_text(COSTLY)
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "main")
    unknown = _limits._new_or_changed(tmp_path, file, "test_never_seen")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    file.write_text("# A comment.\n" + COSTLY + "\ndef test_new():\n    pass\n")
    answers = {name: _limits._new_or_changed(tmp_path, file, name) for name in ("test_costly", "test_new")}
    inside = _limits._new_or_changed(tmp_path, file, "test_inside", "TestGroup")
    other.parent.mkdir()
    file.rename(other)  # not even added to git yet
    moved = _limits._new_or_changed(tmp_path, other, "test_costly")
    other.write_text(COSTLY.replace("helper(4)", "helper(40)"))
    edited = _limits._new_or_changed(tmp_path, other, "test_costly")
    monkeypatch.setenv("PATH", str(tmp_path))
    without_git = _limits._new_or_changed(tmp_path, other, "test_costly")
    assert (unknown, answers, inside) == (False, {"test_costly": False, "test_new": True}, False)
    assert (moved, edited, without_git) == (False, True, False)


def test_a_runner_and_a_linux_machine_judge_what_is_close_by_their_own_speed(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(_limits.sys, "platform", "darwin")
    assert (_limits._here(CLOSE), _limits._here(REFUSED)) == (CLOSE, REFUSED)
    monkeypatch.setattr(_limits.sys, "platform", "linux")  # as slow as GitHub's already
    assert (_limits._here(CLOSE), _limits._here(REFUSED)) == (2 * CLOSE, 2 * REFUSED)
    monkeypatch.setattr(_limits.sys, "platform", "darwin")
    monkeypatch.setenv("CI", "true")
    assert _limits._here(CLOSE) == 2 * CLOSE


@pytest.mark.parametrize(
    ("load", "hosted", "cpu", "outcome"),
    [
        (45.0, "", 0.2, "passed"),  # a busy machine: named, CI judges
        (10.0, "", 0.2, "Waits too long"),
        (45.0, "true", 0.2, "Waits too long"),  # a runner is never too busy to tell
        (45.0, "", 6.0, "Too slow"),  # its own CPU time counts everywhere
    ],
)
def test_a_wait_on_a_busy_machine_is_named_and_left_to_ci(monkeypatch, load, hosted, cpu, outcome):
    monkeypatch.setenv("CI", hosted)
    monkeypatch.setattr(_limits.os, "getloadavg", lambda: (load, 0.0, 0.0))
    monkeypatch.setattr(_limits.os, "cpu_count", lambda: 18)
    again = _limits._Second(f"9.2 s of wall time with {cpu} s of CPU time", 9.2, cpu, [])
    monkeypatch.setattr(_limits, "_again", lambda *_: again)
    item = SimpleNamespace(stash=pytest.Stash())
    item.stash[BUDGET] = 5.0
    report = SimpleNamespace(outcome="passed", longrepr="passed", user_properties=[])
    _limits._repeat(item, SimpleNamespace(clock="8.5 s of wall time"), report)  # type: ignore[arg-type]
    assert outcome in report.longrepr
    assert (report.outcome == "passed") is (outcome == "passed")
    named = [value for _, value in report.user_properties]
    assert named == (
        ["8.5 s of wall time, 9.2 s when repeated; the machine is too busy to tell (load 45 on 18 CPUs), CI will"]
        if outcome == "passed"
        else []
    )


def test_core_refuses_expensive_new_tests_and_says_so(pytestconfig):
    assert pytestconfig.getini("hz_cheap_tests") is True
    standards = (REPO / "docs" / "CODING_STANDARDS.md").read_text(encoding="utf-8")
    assert f"above {CLOSE * 100:.0f} % of their" in standards
    assert f"changed one above {REFUSED * 100:.0f} % fails" in standards


def test_this_suite_runs_with_the_policy(request):
    marker = request.node.get_closest_marker("timeout")
    assert marker
    assert marker.args[0] == scaled(UNIT_HANG)
    assert request.node.stash[BUDGET] == scaled(TIMEOUTS["unit"])


@pytest.mark.parametrize(
    ("value", "expected"), [(None, 1.0), ("3", 3.0), ("2.5", 2.5), ("0.5", 1.0), ("x", 1.0), ("nan", 1.0), ("inf", 1.0)]
)
def test_timeout_scale_reads_the_variable_and_ignores_unusable_values(monkeypatch, value, expected):
    monkeypatch.delenv("HZ_TEST_TIMEOUT_SCALE", raising=False)
    if value is not None:
        monkeypatch.setenv("HZ_TEST_TIMEOUT_SCALE", value)
    assert timeout_scale() == expected
    assert scaled(10) == 10 * expected


def test_a_process_that_hangs_ends_before_its_test_does_so_its_output_is_shown():
    assert scaled(TIMEOUTS["integration"]) < process_hang() < scaled(UNIT_HANG)


def test_scale_multiplies_level_and_explicit_timeouts(monkeypatch):
    monkeypatch.setenv("HZ_TEST_TIMEOUT_SCALE", "3")
    integration_item = item("i", "integration", timeout=60)  # unscaled: the marker under test
    items = [item("u", "unit"), integration_item]
    pytest_collection_modifyitems(config(MARKERS), items)  # type: ignore[arg-type]
    assert [i.markers["timeout"].args[0] for i in items] == [180, 180]
    assert items[0].stash[BUDGET] == 15


def test_coding_standards_state_the_enforced_timeouts():
    """The tests table in docs/CODING_STANDARDS.md (shared with plugins) says what TIMEOUTS enforces."""
    standards = (REPO / "docs" / "CODING_STANDARDS.md").read_text(encoding="utf-8")
    documented = {
        level: int(seconds)
        for level, seconds in re.findall(r"^\| `(\w+)` \|.*\| (\d+) s\b[^|]*\|$", standards, re.MULTILINE)
    }
    assert documented == TIMEOUTS
    for level in ("unit", "integration"):
        assert f"| {TIMEOUTS[level]} s of CPU time; a hang ends after {UNIT_HANG} s |" in standards


@pytest.mark.parametrize("pyproject", ["pyproject.toml", "template/pyproject.toml.jinja"])
def test_marker_descriptions_state_the_enforced_timeouts(pyproject):
    text = (REPO / pyproject).read_text(encoding="utf-8")
    described = {level: int(seconds) for level, seconds in re.findall(r'"(\w+): [^"]*Timeout (\d+) s\b', text)}
    assert described == TIMEOUTS
    for level in ("unit", "integration"):
        assert f"Timeout {TIMEOUTS[level]} s of CPU time; a hang ends after {UNIT_HANG} s." in text


def test_plugins_get_the_policy_from_heinzel_testing():
    """The template's conftest keeps fixtures only; a copy of the policy would drift (it had no timeouts)."""
    conftest = (REPO / "template" / "tests" / "conftest.py.jinja").read_text(encoding="utf-8")
    assert "pytest_collection_modifyitems" not in conftest
    assert "CATEGORIES" not in conftest


class Chatter:
    """A test-only chat adapter that reads and posts."""

    def messages(self, channel: str, window: object) -> list[object]:
        return [channel, window]

    def post(self, channel: str, text: str, thread: str | None = None) -> object:
        return (channel, text, thread)


def test_assert_adapter_accepts_a_class_or_an_instance_that_implements_its_modes():
    from heinzel.testing import assert_adapter

    assert_adapter(Chatter, "chat", modes={"read", "write"})
    assert_adapter(Chatter(), "chat")


def test_assert_adapter_names_missing_methods_and_other_parameters():
    from heinzel.testing import assert_adapter

    class Partial:
        def messages(self, channel: str) -> list[object]:
            return [channel]

        def transcripts(self, window: object) -> list[object]:
            return [window]

    with pytest.raises(AssertionError, match=r"messages takes \(channel\), the protocol \(channel, window\)"):
        assert_adapter(Partial, "chat")
    with pytest.raises(AssertionError, match=r"ended is missing \(mode read\); transcript is missing \(mode read\)"):
        assert_adapter(Partial(), "meetings")
    with pytest.raises(
        AssertionError, match=r"^Partial doesn't implement chat \(Chat\): post is missing \(mode write\)$"
    ):
        assert_adapter(Partial, "chat", modes={"write"})


class OlderBoard:
    """A tracker adapter written before `create` took `fields` (ADR 0178)."""

    def create(self, project: str, title: str, body: str, reporter: str, labels: list[str]) -> object:
        return None

    def claim(self, key: str, actor: str) -> object:
        return None

    def transition(self, key: str, state: str, actor: str, note: str | None = None) -> object:
        return None

    def note(self, key: str, text: str, actor: str) -> object:
        return None

    def attach(self, key: str, name: str, data: bytes, media_type: str, actor: str) -> object:
        return None

    def close(self, key: str, actor: str, reason: str) -> object:
        return None


def test_assert_adapter_accepts_an_adapter_written_before_a_keyword_the_contract_grew_by():
    from heinzel.testing import assert_adapter

    class Odd(OlderBoard):
        def create(  # noqa: PLR0913 - the protocol's shape
            self, project: str, title: str, body: str, reporter: str, labels: list[str], *, fields: object = ()
        ) -> object:
            return None

    assert_adapter(OlderBoard, "tracker", modes={"write"})
    with pytest.raises(AssertionError, match=r"create takes \(.*fields=\(\)\), the protocol \(.*fields=None\)"):
        assert_adapter(Odd, "tracker", modes={"write"})


def test_assert_adapter_compares_parameter_defaults_too():
    from heinzel.testing import assert_adapter

    class Poster:
        def post(self, channel: str, text: str, thread: str) -> object:
            return (channel, text, thread)

    with pytest.raises(
        AssertionError, match=r"post takes \(channel, text, thread\), the protocol \(channel, text, thread=None\)"
    ):
        assert_adapter(Poster, "chat", modes={"write"})


def test_assert_adapter_refuses_unknown_capabilities():
    from heinzel.testing import assert_adapter

    with pytest.raises(ValueError, match="Unknown capability 'spreadsheets'"):
        assert_adapter(Chatter, "spreadsheets")


def test_isolation_forces_the_environment_backend_and_drops_credential_variables(monkeypatch):
    from heinzel.testing import isolate_credentials

    monkeypatch.setenv("HZ_SYSTEM_CREDENTIAL__BACKEND", "keyring")
    monkeypatch.setenv("HZ_CREDENTIAL_EXAMPLE_API_TOKEN", "from-the-developer")
    isolate_credentials(monkeypatch)
    assert os.environ["HZ_SYSTEM_CREDENTIAL__BACKEND"] == "environment"
    assert "HZ_CREDENTIAL_EXAMPLE_API_TOKEN" not in os.environ


def test_no_test_reaches_the_developers_google_cli_sign_in(monkeypatch, tmp_path):
    from heinzel.testing import isolate_google_cli

    monkeypatch.setenv("GOOGLE_WORKSPACE_CLI_CONFIG_DIR", "/Users/ada/.config/gws")
    monkeypatch.setenv("GOOGLE_WORKSPACE_CLI_TOKEN", "from-the-developer")
    isolate_google_cli(monkeypatch, tmp_path)
    directory = Path(os.environ["GOOGLE_WORKSPACE_CLI_CONFIG_DIR"])
    assert directory.parent == tmp_path
    assert directory.is_dir()
    assert not list(directory.iterdir())
    assert "GOOGLE_WORKSPACE_CLI_TOKEN" not in os.environ


def test_every_test_has_an_empty_google_cli_configuration():
    directory = Path(os.environ["GOOGLE_WORKSPACE_CLI_CONFIG_DIR"])
    assert directory.is_dir()
    assert not list(directory.iterdir())


def test_the_terminal_is_pinned_to_ci_width_and_no_colour():
    """CI runs at 80 columns with FORCE_COLOR set; a developer's terminal has neither, so tests pin both."""
    from heinzel.testing import pin_terminal

    environ = {"FORCE_COLOR": "1", "NO_COLOR": "1", "COLUMNS": "200"}
    pin_terminal(environ)
    assert environ["COLUMNS"] == environ["TERMINAL_WIDTH"] == "80"
    assert environ["_TYPER_FORCE_DISABLE_TERMINAL"] == "1"
    assert not {"FORCE_COLOR", "NO_COLOR"} & environ.keys()


def test_every_test_runs_in_the_pinned_terminal():
    assert os.environ["COLUMNS"] == "80"
    assert "FORCE_COLOR" not in os.environ


def test_help_wraps_at_the_pinned_width(hz):
    widest = max(len(line) for line in hz("--help", json=False).output.splitlines())
    assert widest <= 80


def test_no_test_checks_for_updates():
    """Every `hz` a test starts, in-process or not, inherits this (ADR 0031): the suite never asks GitHub."""
    assert os.environ["HZ_UPDATE_CHECK"] == "false"


def test_each_test_has_distinct_empty_private_directories():
    directories = [Path(os.environ[name]) for name in OWN_DIRECTORIES]
    assert len(set(directories)) == len(OWN_DIRECTORIES)
    for directory in directories:
        assert directory.is_dir()
        assert list(directory.iterdir()) == []
        if os.name == "posix":
            assert stat.S_IMODE(directory.stat().st_mode) == 0o700


def test_repeated_isolation_never_shares_directories_and_restores_the_previous_environment(tmp_path_factory):
    before = {name: os.environ[name] for name in OWN_DIRECTORIES}
    created = []
    for _ in range(2):
        with pytest.MonkeyPatch.context() as patch:
            hz_isolation.__wrapped__(patch, tmp_path_factory)
            current = {Path(os.environ[name]) for name in OWN_DIRECTORIES}
            assert len(current) == len(OWN_DIRECTORIES)
            assert all(path.is_dir() and not list(path.iterdir()) for path in current)
            created.append(current)
        assert {name: os.environ[name] for name in OWN_DIRECTORIES} == before
    assert created[0].isdisjoint(created[1])


def test_assert_adapter_skips_what_an_adapter_declares_unsupported_and_checks_self_methods():
    from heinzel.testing import assert_adapter

    class SelfOnly:
        unsupported = ("messages", "post")

        def notify_self(self, text: str, *, thread: str | None = None, context: str | None = None) -> object:
            return (text, thread, context)

        def ask_self(self, question: str, *, options=(), timeout: float) -> object:
            return (question, options, timeout)

    with pytest.raises(AssertionError, match=r"ask_self takes \(question, options=\(\), timeout\), the protocol"):
        assert_adapter(SelfOnly, "chat", modes={"read", "write"})


def test_no_test_runs_in_the_accounts_real_home():
    real = account_home()
    assert Path.home().resolve() != real
    assert Path(os.environ["HOME"]).resolve() != real
    assert not any(Path.home().iterdir())  # and the one it has is empty


def test_undoing_the_tests_monkeypatch_keeps_its_own_home(monkeypatch):
    own = Path.home()
    monkeypatch.setenv("HOME", "/somewhere")
    monkeypatch.undo()
    assert Path.home() == own
    assert own.resolve() != account_home()


@pytest.mark.parametrize(
    ("value", "reaches"),
    [
        ("{home}", True),
        ("{home}/.local/share/heinzel", True),
        ("{home}/Library/Application Support/heinzel", True),
        ("{home}/Applications", True),
        ("{home}/Code/heinzel/.pytest-tmp/hz", False),  # a checkout's own temporary folder
        ("{other}", False),
    ],
)
def test_a_directory_reaches_the_home_when_it_is_the_home_or_where_its_settings_live(tmp_path, value, reaches):
    home, other = tmp_path / "home", tmp_path / "other"
    environ = {"HZ_DATA_DIR": value.format(home=home, other=other)}
    assert reaching_home(environ, home.resolve(), ["HZ_DATA_DIR"]) == (["HZ_DATA_DIR"] if reaches else [])


def test_a_missing_home_reaches_the_real_one_and_an_unset_hz_directory_does_not(tmp_path):
    assert reaching_home({}, tmp_path, ["HOME", "HZ_DATA_DIR"]) == ["HOME"]


def test_isolating_the_home_keeps_the_download_caches_only_where_nothing_moved_them(monkeypatch, tmp_path):
    home = tmp_path / "real"
    (home / ".cache/uv").mkdir(parents=True)
    (home / ".npm").mkdir()
    for name in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "PLAYWRIGHT_BROWSERS_PATH", "NPM_CONFIG_CACHE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.setenv("NPM_CONFIG_CACHE", "/elsewhere")
    with pytest.MonkeyPatch.context() as patch:
        isolate_home(patch, tmp_path / "own", home)
        assert os.environ["HOME"] == str(tmp_path / "own")
        assert os.environ["UV_CACHE_DIR"] == str(home / ".cache/uv")
        assert os.environ["NPM_CONFIG_CACHE"] == "/elsewhere"  # set already: kept
        assert "UV_PYTHON_INSTALL_DIR" not in os.environ  # no such cache in that home
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    with pytest.MonkeyPatch.context() as patch:
        isolate_home(patch, tmp_path / "own", home)
        assert "UV_CACHE_DIR" not in os.environ  # uv already caches under XDG_CACHE_HOME


def _autouse_fixtures(tree: ast.Module) -> list[ast.FunctionDef]:
    def autouse(decorator: ast.expr) -> bool:
        return isinstance(decorator, ast.Call) and any(
            k.arg == "autouse" and isinstance(k.value, ast.Constant) and k.value.value for k in decorator.keywords
        )

    return [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and any(map(autouse, f.decorator_list))]


@pytest.mark.parametrize("conftest", sorted((REPO / "tests").rglob("conftest.py")), ids=lambda p: str(p.parent.name))
def test_no_autouse_fixture_imports_a_module_inside_the_first_tests_clock(conftest):
    """`monkeypatch.setattr("a.b.c", ...)` imports `a.b` when the first test sets up, inside its 5 s (bead 6dfk6).

    The unit model guard imported pydantic_ai.models that way: 0.8 s idle on the Mac mini, past 5 s at load 30, on
    whichever test a worker ran first. Patch an object the conftest imported at collection instead.
    """
    by_name = [
        f"{fixture.name}: {ast.unparse(call.args[0])}"
        for fixture in _autouse_fixtures(ast.parse(conftest.read_text(encoding="utf-8")))
        for call in ast.walk(fixture)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "setattr"
        and call.args
        and isinstance(call.args[0], ast.Constant)
        and isinstance(call.args[0].value, str)
    ]
    assert not by_name, f"Patch an imported object, not a dotted name: {by_name}"
