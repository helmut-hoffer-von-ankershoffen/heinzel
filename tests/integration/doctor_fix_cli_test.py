"""`hz system doctor fix` through the CLI: the notebook sequence, prompted and without a person.

The machine: a stale continuity marker, an abandoned mutation gate, a daemon launchd will not load until the person
allows Heinzel in the background, and a historical web launcher. The real continuity check and walk run over fakes.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from heinzel.heads.cli import _setup, build
from heinzel.kernel._lifecycle_repair import LifecycleRepair, NeedsPersonError, PersonAction, RepairFinding
from heinzel.modules.system._repair import CONTINUITY, DAEMON, GATES, WEB, Continuity
from heinzel.modules.system.doctor import _repair_walk

pytestmark = pytest.mark.integration


class Notebook:
    """The company Mac after an interrupted update: each part broken until its fix (or the person) mends it."""

    def __init__(self, tmp_path: Path) -> None:
        self.prefix = tmp_path / "tool"
        self.prefix.mkdir()
        (self.prefix / ".heinzel-startup-pending").write_text("")
        self.mutation, self.allowed, self.loaded, self.migrated = True, False, False, False
        self.done: list[str] = []
        self.installation = SimpleNamespace(
            prefix=self.prefix,
            is_tool=True,
            startup_state_matches=lambda: not (self.prefix / ".heinzel-startup-pending").exists(),
            clear_stale_startup_pending=self._clear,
            startup_fingerprint=lambda: "fixture",
        )

    def _clear(self) -> bool:
        (self.prefix / ".heinzel-startup-pending").unlink()
        return True

    def gates(self) -> RepairFinding | None:
        if not self.mutation:
            return None
        return RepairFinding(GATES, "mutation-pending.json remained", "Recover it", apply=self._recover, automatic=True)

    def _recover(self) -> str:
        self.mutation = False
        self.done.append("recovered")
        return "archived mutation-pending.json with its receipt"

    def daemon(self) -> RepairFinding | None:
        if self.loaded:
            return None
        return RepairFinding(DAEMON, "The daemon is not loaded.", "Restart it", apply=self._restart, automatic=True)

    def _restart(self) -> str:
        if not self.allowed:
            msg = "launchd refused to load the daemon (Bootstrap failed: 1: Operation not permitted, exit 1)."
            raise NeedsPersonError(msg, PersonAction("Turn on Heinzel under Allow in the Background.", "x-pane"))
        self.loaded = True
        self.done.append("restarted")
        return "restarted the daemon on hz 0.9.75"

    def web(self) -> RepairFinding | None:
        if self.migrated:
            return None
        return RepairFinding(WEB, "An older web launcher.", "Migrate it", apply=self._migrate, automatic=True)

    def _migrate(self) -> str:
        self.migrated = True
        self.done.append("migrated")
        return "migrated the web launcher on port 8737"

    def repair(self) -> LifecycleRepair:
        return LifecycleRepair(
            checks=(
                (GATES, self.gates),
                (CONTINUITY, Continuity(self.installation).finding),
                (DAEMON, self.daemon),
                (WEB, self.web),
            ),
            needs={CONTINUITY: (GATES,), DAEMON: (GATES, CONTINUITY), WEB: (CONTINUITY,)},
        )


@pytest.fixture
def notebook(make_kernel, tmp_path, monkeypatch):
    machine = Notebook(tmp_path)
    kernel = make_kernel(builtins=True)
    kernel.bind(LifecycleRepair, machine.repair())
    monkeypatch.setattr(_repair_walk.sys, "platform", "darwin")
    opened: list[str] = []

    def allow(_url: str) -> None:
        opened.append(_url)
        machine.allowed = True  # the person turns the switch on while the pane is open

    monkeypatch.setattr(_repair_walk, "_open_pane", allow)
    return SimpleNamespace(machine=machine, kernel=kernel, opened=opened)


def hz(kernel, *args, stdin=None):
    result = CliRunner().invoke(build(kernel), ["system", "doctor", "fix", *args], input=stdin)
    return result.exit_code, result.output


def test_the_notebook_sequence_is_repaired_step_by_step_in_a_terminal(notebook, monkeypatch):
    monkeypatch.setattr(_setup, "has_terminal", lambda: True)
    # Enter is yes: gates, marker, restart (refused: the person acts, Enter), restart again, web.
    _code, output = hz(notebook.kernel, stdin="\n" * 8)
    said = " ".join(output.split())
    assert notebook.machine.done == ["recovered", "restarted", "migrated"]
    assert notebook.opened == ["x-pane"]
    assert not (notebook.machine.prefix / ".heinzel-startup-pending").exists()
    assert "Fix: Recover it? [Y/n]" in said
    assert "Only you can do this: Turn on Heinzel under Allow in the Background." in said
    assert "Press Enter when you are done" in said
    assert "Paste this to support" not in said


def test_without_a_terminal_only_automatic_fixes_run_and_the_person_step_is_reported(notebook, monkeypatch):
    monkeypatch.setattr(_setup, "has_terminal", lambda: False)
    code, output = hz(notebook.kernel, "--json")
    assert code == 1
    steps = {step["check"]: step for step in json.loads(output)["steps"]}
    assert {name: step["outcome"] for name, step in steps.items()} == {
        GATES: "fixed",
        CONTINUITY: "fixed",
        DAEMON: "needs-you",
        WEB: "fixed",
    }
    assert "Allow in the Background" in steps[DAEMON]["detail"]
    assert "Operation not permitted, exit 1" in json.loads(output)["support"]
    assert notebook.opened == []


def test_a_dry_run_changes_nothing(notebook, monkeypatch):
    monkeypatch.setattr(_setup, "has_terminal", lambda: True)
    _code, output = hz(notebook.kernel, "--dry-run", "--json")
    assert [step["outcome"] for step in json.loads(output)["steps"]] == ["planned"] * 4
    assert notebook.machine.done == []
    assert (notebook.machine.prefix / ".heinzel-startup-pending").exists()
