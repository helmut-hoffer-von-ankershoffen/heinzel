"""`hz system doctor fix` through the CLI: the notebook sequence, prompted and without a person.

The machine: a stale continuity marker, an abandoned mutation gate, a daemon launchd will not load until the person
allows Heinzel in the background, and a historical web launcher. The real continuity check and walk run over fakes.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.kernel import ScriptedPrompter
from heinzel.kernel._lifecycle_repair import LifecycleRepair, NeedsPersonError, PersonAction, RepairFinding
from heinzel.modules.system import doctor
from heinzel.modules.system._repair import CONTINUITY, DAEMON, GATES, WEB, Continuity
from heinzel.modules.system.doctor import _repair_walk
from heinzel.testing.heads import OperationNotExposedError, operate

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


def test_the_notebook_sequence_is_repaired_step_by_step_in_a_terminal(notebook):
    # Enter is yes: gates, marker, restart (refused: the person acts, Enter), restart again, web.
    prompter = ScriptedPrompter([""] * 8)
    report = doctor.fix(notebook.kernel, prompter)
    said = " ".join(prompter.transcript)
    assert [step.outcome for step in report.steps] == ["fixed"] * 4
    assert report.support is None
    assert notebook.machine.done == ["recovered", "restarted", "migrated"]
    assert notebook.opened == ["x-pane"]
    assert not (notebook.machine.prefix / ".heinzel-startup-pending").exists()
    assert "Fix: Recover it? [Y/n]" in said
    assert "Only you can do this: Turn on Heinzel under Allow in the Background." in said
    assert "Press Enter when you are done" in said


def test_without_a_terminal_and_a_yes_nothing_is_changed_and_both_ways_to_agree_are_named(notebook):
    result = operate("cli", notebook.kernel, "system.doctor.fix")
    assert result.status == 1
    payload = result.payload
    assert isinstance(payload, dict)
    steps = {step["check"]: step for step in payload["steps"]}
    assert {name: step["outcome"] for name, step in steps.items()} == {
        GATES: "needs-you",
        CONTINUITY: "blocked-by",
        DAEMON: "blocked-by",
        WEB: "blocked-by",
    }
    assert "--yes" in steps[GATES]["detail"]
    assert notebook.machine.done == []
    assert (notebook.machine.prefix / ".heinzel-startup-pending").exists()
    assert notebook.opened == []


def test_with_a_yes_only_automatic_fixes_run_and_the_person_step_is_reported(notebook):
    result = operate("cli", notebook.kernel, "system.doctor.fix", yes=True)
    assert result.status == 1
    payload = result.payload
    assert isinstance(payload, dict)
    steps = {step["check"]: step for step in payload["steps"]}
    assert {name: step["outcome"] for name, step in steps.items()} == {
        GATES: "fixed",
        CONTINUITY: "fixed",
        DAEMON: "needs-you",
        WEB: "fixed",
    }
    assert "Allow in the Background" in steps[DAEMON]["detail"]
    assert "Operation not permitted, exit 1" in payload["support"]
    assert notebook.opened == []


def test_a_dry_run_changes_nothing(notebook):
    result = operate("cli", notebook.kernel, "system.doctor.fix", dry_run=True)
    assert isinstance(result.payload, dict)
    assert [step["outcome"] for step in result.payload["steps"]] == ["planned"] * 4
    assert notebook.machine.done == []
    assert (notebook.machine.prefix / ".heinzel-startup-pending").exists()


def test_only_the_command_line_offers_it(notebook):
    for head in ("mcp", "api"):
        with pytest.raises(OperationNotExposedError):
            operate(head, notebook.kernel, "system.doctor.fix")


def test_the_text_report_names_each_outcome_and_the_support_summary(notebook):
    from rich.console import Console

    from heinzel.kernel import Prompter

    console = Console(width=200, record=True, color_system=None)
    console.print(doctor._render_fix(doctor.fix(notebook.kernel, Prompter())))
    said = " ".join(console.export_text().split())
    assert "Repair" in said
    assert "needs you" in said
    assert "Paste this to support" in said


def test_the_system_module_lists_the_checks_in_the_order_they_hold_each_other(make_kernel):
    from heinzel.modules.system._repair import lifecycle_repair

    repair = lifecycle_repair(make_kernel(builtins=True))
    assert [name for name, _look in repair.checks] == [GATES, CONTINUITY, DAEMON, WEB]
    assert repair.needs == {CONTINUITY: (GATES,), DAEMON: (GATES, CONTINUITY), WEB: (CONTINUITY,)}


def test_heal_runs_the_automatic_fixes_in_the_background_and_escalates_the_block_once(notebook, monkeypatch):
    from dataclasses import replace

    from heinzel.modules.system.doctor import _self_heal

    monkeypatch.setattr(_self_heal, "SETTLE_SECONDS", 0.0)
    machine = notebook.machine
    watched = replace(machine.repair(), watch=lambda: [] if machine.loaded else ["The daemon is not loaded."])
    notebook.kernel.bind(LifecycleRepair, watched)
    first = operate("cli", notebook.kernel, "system.doctor.heal").payload
    assert isinstance(first, dict)
    assert (first["outcome"], first["escalated"]) == ("blocked", True)
    assert notebook.opened == []  # nothing opens by itself: the status item offers the one button
    assert machine.done == ["recovered", "migrated"]
    state = notebook.kernel.settings.state_dir / "daemon" / _self_heal.STATE
    assert '"blocked": true' in state.read_text()
    machine.allowed = True
    monkeypatch.setattr(_self_heal, "RECENT", _self_heal.timedelta(0))
    second = operate("cli", notebook.kernel, "system.doctor.heal").payload
    assert isinstance(second, dict)
    assert second["outcome"] == "repaired"
    assert machine.done == ["recovered", "migrated", "restarted"]


def test_heal_is_offered_only_on_the_command_line(notebook):
    for head in ("mcp", "api"):
        with pytest.raises(OperationNotExposedError):
            operate(head, notebook.kernel, "system.doctor.heal")


def test_the_system_module_watches_the_background_services(make_kernel):
    from heinzel.modules.system._repair import lifecycle_repair

    repair = lifecycle_repair(make_kernel(builtins=True))
    assert repair.watch is not None
    assert repair.watch() == []  # a fresh profile has no daemon, no web service and no journal


def test_allow_background_is_offered_to_the_person_not_to_agents(make_kernel, monkeypatch):
    from heinzel.modules.system.daemon import _heal_note

    opened: list[list[str]] = []
    monkeypatch.setattr(_heal_note.sys, "platform", "linux")
    kernel = make_kernel(builtins=True)
    result = operate("cli", kernel, "system.daemon.allow-background")
    assert isinstance(result.payload, dict)
    assert result.payload["opened"] is False
    assert opened == []
    with pytest.raises(OperationNotExposedError):
        operate("mcp", kernel, "system.daemon.allow-background")
