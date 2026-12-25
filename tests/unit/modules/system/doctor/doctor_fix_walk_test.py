"""`hz system doctor fix` walks each check: look, say, ask, fix, look again; a person's step waits for them."""

import io
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console

from heinzel import HeinzelError
from heinzel.kernel import Installation, Prompter, ScriptedPrompter, Status
from heinzel.kernel._lifecycle_repair import LifecycleRepair, NeedsPersonError, PersonAction, RepairFinding
from heinzel.modules.system import doctor
from heinzel.modules.system._repair import Continuity, lifecycle_repair
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.doctor import _repair_walk
from heinzel.modules.system.doctor._repair_walk import Walk, support_summary
from heinzel.modules.system.doctor._self_heal import next_look

pytestmark = pytest.mark.unit

PANE = "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"


class Part:
    """A repairable part: broken until its fix ran `fixes` times; each fix is recorded."""

    def __init__(self, *, automatic=True, fixes=1, raises=None, person=None):
        self.left, self.automatic, self.raises, self.person = fixes, automatic, raises, person
        self.applied = 0

    def look(self):
        if self.left <= 0:
            return None
        return RepairFinding(
            check="part",
            problem=f"it is broken ({self.left} to go)",
            action="mend it",
            apply=self.mend,
            automatic=self.automatic,
            person=self.person,
        )

    def mend(self):
        self.applied += 1
        if self.raises is not None:
            raised, self.raises = self.raises, None
            raise raised
        self.left -= 1
        return f"mended {self.applied}"


def test_a_healthy_part_asks_nothing():
    prompter = ScriptedPrompter()
    [step] = Walk(prompter, dry_run=False, guided=True).run(LifecycleRepair(checks=(("part", lambda: None),)))
    assert (step.check, step.outcome) == ("part", "healthy")
    assert prompter.transcript == ["part: healthy."]


def test_the_guided_walk_says_asks_fixes_and_looks_again():
    part = Part(fixes=2)
    prompter = ScriptedPrompter(["", "y"])  # Enter is yes
    [step] = Walk(prompter, dry_run=False, guided=True).run(LifecycleRepair(checks=(("part", part.look),)))
    assert (step.outcome, step.detail) == ("fixed", "mended 1; mended 2")
    assert prompter.transcript == [
        "part: it is broken (2 to go)",
        "Fix: mend it? [Y/n] ",
        "Done: mended 1. Looking again.",
        "part: it is broken (1 to go)",
        "Fix: mend it? [Y/n] y",
        "Done: mended 2. Looking again.",
        "part: fixed.",
    ]


def test_a_declined_fix_changes_nothing():
    part = Part()
    [step] = Walk(ScriptedPrompter(["n"]), dry_run=False, guided=True).run(LifecycleRepair(checks=(("p", part.look),)))
    assert step.outcome == "declined"
    assert part.applied == 0


def test_a_dry_run_only_plans():
    part = Part()
    [step] = Walk(Prompter(), dry_run=True, guided=False).run(LifecycleRepair(checks=(("p", part.look),)))
    assert (step.outcome, step.found, step.action) == ("planned", "it is broken (1 to go)", "mend it")
    assert part.applied == 0


def test_without_a_person_only_automatic_fixes_run():
    automatic, confirmed = Part(), Part(automatic=False)
    steps = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepair(checks=(("a", automatic.look), ("b", confirmed.look)))
    )
    assert [step.outcome for step in steps] == ["fixed", "needs-you"]
    assert "run `hz system doctor fix`" in steps[1].detail
    assert confirmed.applied == 0


def test_a_person_step_opens_the_pane_waits_and_the_fix_runs_again(monkeypatch):
    monkeypatch.setattr(_repair_walk.sys, "platform", "darwin")
    person = PersonAction("Turn on Heinzel under Allow in the Background.", PANE)
    part = Part(
        raises=NeedsPersonError("launchd refused to load the daemon (Operation not permitted, exit 1).", person)
    )
    opened = []
    prompter = ScriptedPrompter(["", "", ""])
    [step] = Walk(prompter, dry_run=False, guided=True, open_pane=opened.append).run(
        LifecycleRepair(checks=(("p", part.look),))
    )
    assert opened == [PANE]
    assert "Only you can do this: Turn on Heinzel under Allow in the Background." in prompter.transcript
    assert "Press Enter when you are done: " in prompter.transcript
    assert (step.outcome, part.applied) == ("fixed", 2)


def test_without_a_person_and_without_yes_nothing_is_repaired():
    """An agent or a script can't be asked: the finding comes back with the two ways to say yes."""
    part = Part()
    [step] = Walk(Prompter(), dry_run=False, guided=False).run(LifecycleRepair(checks=(("p", part.look),)))
    assert (part.applied, step.outcome) == (0, "needs-you")
    assert step.detail == (
        "nobody could be asked, so nothing was changed: run `hz system doctor fix` in a terminal, or "
        "`hz system doctor fix --yes`"
    )


@pytest.mark.parametrize(("arguments", "applied"), [({}, 0), ({"dry_run": True}, 0), ({"yes": True}, 1)])
def test_the_command_repairs_without_a_terminal_only_with_yes(make_kernel, arguments, applied):
    part = Part()
    kernel = make_kernel(builtins=True)
    kernel.bind(LifecycleRepair, LifecycleRepair(checks=(("p", part.look),)))
    report = doctor.fix(kernel, Prompter(), **arguments)
    assert (part.applied, report.guided) == (applied, False)
    assert doctor._fix_exit_code(report) == (0 if applied or arguments else 1)


def test_a_person_step_without_a_person_is_reported():
    person = PersonAction("Turn it on.", PANE)
    part = Part(raises=NeedsPersonError("blocked by policy", person))
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepair(checks=(("p", part.look),))
    )
    assert step.outcome == "needs-you"
    assert "blocked by policy" in step.detail
    assert "Turn it on." in step.detail


def test_a_failed_fix_ends_the_check_with_its_words_for_support():
    part = Part(raises=HeinzelError("launchd refused (Bootstrap failed: 5: Input/output error, exit 5)."))
    steps = Walk(ScriptedPrompter([""]), dry_run=False, guided=True).run(LifecycleRepair(checks=(("p", part.look),)))
    assert steps[0].outcome == "failed"
    summary = support_summary(steps)
    assert summary is not None
    assert summary.startswith("hz ")
    assert "- part: failed: it is broken (1 to go) launchd refused (Bootstrap failed: 5" in summary


def test_a_fix_that_does_not_hold_fails_instead_of_looping():
    finding = RepairFinding(check="p", problem="stuck", action="mend", apply=lambda: "did it", automatic=True)
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepair(checks=(("p", lambda: finding),))
    )
    assert (step.outcome, step.detail) == ("failed", "Heinzel did this, and it is still wrong: did it")


GOES_ON = "Nothing is broken: Heinzel is at work and goes on by itself."


def _at_work(let_go=lambda: "it let go"):
    return RepairFinding(
        check="gates", problem="an update runs", action="wait", apply=let_go, automatic=True, goes_on=GOES_ON
    )


def test_what_heinzel_ends_by_itself_is_no_fix_that_failed():
    """The lock was let go and the next step of the same update took it again: nothing is wrong with that."""
    for finding in (_at_work(), replace(_at_work(), apply=None)):
        looks = []
        repair = LifecycleRepair(
            checks=(("gates", lambda finding=finding: finding), ("web", lambda looks=looks: looks.append("web"))),
            needs={"web": ("gates",)},
        )
        steps = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(repair)
        assert [(step.check, step.outcome) for step in steps] == [("gates", "waiting"), ("web", "waiting")]
        assert (steps[0].found, steps[0].detail) == ("an update runs", GOES_ON)
        assert steps[1].detail == "looked at once this is over: gates"
        assert looks == []
        assert support_summary(steps) is None  # nothing for support, and no "blocked"


def test_a_wait_that_ends_in_vain_is_a_failure_with_its_words_for_support():
    """Nobody knows then whether Heinzel still works on it or hangs."""

    def held():
        msg = "still held after 3 minutes"
        raise HeinzelError(msg)

    repair = LifecycleRepair(checks=(("gates", lambda: _at_work(held)),))
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(repair)
    assert (step.outcome, step.detail) == ("failed", "still held after 3 minutes")
    summary = support_summary([step])
    assert summary is not None
    assert "still held after 3 minutes" in summary


def test_a_person_is_not_asked_to_fix_what_goes_on_by_itself():
    prompter = ScriptedPrompter([])
    [step] = Walk(prompter, dry_run=False, guided=True).run(
        LifecycleRepair(checks=(("gates", lambda: replace(_at_work(), apply=None)),))
    )
    assert step.outcome == "waiting"
    assert prompter.transcript == ["gates: an update runs", GOES_ON]


@pytest.mark.parametrize(
    ("state", "said"),
    [
        ({"checked_at": "2026-12-25T11:58:00Z"}, "2026-12-25T12:03:00+00:00"),
        ({"checked_at": "2026-12-25T11:58:00Z", "retry_at": "2026-12-25T12:40:00Z"}, "2026-12-25T12:40:00+00:00"),
        ({"checked_at": "2026-12-25T11:54:00Z"}, "2026-12-25T12:00:00+00:00"),  # overdue: any moment now
        ({"checked_at": "2026-12-25T11:30:00Z"}, None),  # nobody looks: neither the web server nor the app runs
        ({}, None),
    ],
)
def test_the_report_says_when_heinzel_looks_again_by_itself(tmp_path, state, said):
    if state:
        (tmp_path / "self-heal.json").write_text(json.dumps(state))
        (tmp_path / "self-heal.json").chmod(0o600)
    found = next_look(tmp_path, datetime(2026, 12, 25, 12, 0, tzinfo=UTC))
    assert (found and found.isoformat()) == said


@pytest.mark.parametrize("outcome", ["failed", "waiting", "fixed"])
def test_only_an_unfinished_repair_names_the_next_look(outcome):
    at = datetime(2026, 12, 25, 12, 3, tzinfo=UTC)
    health = doctor.HealthReport(status=Status.UP, checks={})
    step = _repair_walk.FixStep(check="gates", outcome=outcome)
    report = doctor.FixReport(dry_run=False, guided=False, steps=[step], next_look=at, health=health)
    console = Console(width=200, record=True, file=io.StringIO())
    console.print(doctor._render_fix(report))
    line = f"Heinzel looks again by itself at about {at.astimezone():%H:%M}."
    assert (line in console.export_text()) is (outcome != "fixed")


def test_a_check_that_cannot_look_fails_and_the_next_one_still_runs():
    def broken():
        msg = "fixture inspection failure"
        raise HeinzelError(msg)

    steps = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepair(checks=(("a", broken), ("b", lambda: None)))
    )
    assert [(s.outcome, s.detail) for s in steps] == [
        ("failed", "could not be checked: fixture inspection failure"),
        ("healthy", ""),
    ]
    assert support_summary(steps[1:]) is None


def test_a_check_whose_prerequisite_is_not_fixed_is_blocked_by_it():
    gate = RepairFinding(check="gates", problem="a gate", action="Nothing hz may do automatically.")
    looked = []
    repair = LifecycleRepair(
        checks=(("gates", lambda: gate), ("continuity", lambda: looked.append("c")), ("web", lambda: None)),
        needs={"continuity": ("gates",), "web": ("continuity",)},
    )
    steps = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(repair)
    assert [(s.check, s.outcome, s.detail) for s in steps] == [
        ("gates", "needs-you", ""),
        ("continuity", "blocked-by", "gates"),
        ("web", "blocked-by", "continuity"),
    ]
    assert looked == []
    assert "- continuity: blocked-by: gates" in (support_summary(steps) or "")


def test_a_dry_run_looks_at_every_check_even_behind_a_blocker():
    gate = RepairFinding(check="gates", problem="a gate", action="report")
    repair = LifecycleRepair(checks=(("gates", lambda: gate), ("web", lambda: None)), needs={"web": ("gates",)})
    steps = Walk(Prompter(), dry_run=True, guided=False).run(repair)
    assert [s.outcome for s in steps] == ["planned", "healthy"]


def test_a_person_may_take_several_steps_before_a_check_ends(monkeypatch):
    """One Login Items wait, then another, does not end in `failed`: each wait allows the same finding again."""
    monkeypatch.setattr(_repair_walk.sys, "platform", "linux")
    waits = {"left": 3}

    def look():
        if waits["left"] == 0:
            return None
        return RepairFinding(check="p", problem="off", action="turn it on", person=PersonAction("Turn it on."))

    def text(_question, default=""):
        waits["left"] -= 1
        return default

    prompter = ScriptedPrompter()
    monkeypatch.setattr(prompter, "text", text)
    [step] = Walk(prompter, dry_run=False, guided=True).run(LifecycleRepair(checks=(("p", look),)))
    assert step.outcome == "healthy"
    assert waits["left"] == 0


def test_the_support_summary_shows_the_home_folder_as_a_tilde():
    from heinzel.modules.system.doctor._repair_walk import FixStep

    home = str(Path.home())
    summary = support_summary([FixStep(check="p", outcome="failed", found=f"in {home}/tool", detail="exit 5")])
    assert summary is not None
    assert home not in summary
    assert "in ~/tool exit 5" in summary


# Installation continuity


@pytest.fixture(autouse=True)
def final_release(monkeypatch):
    """The running hz is a final release, whose reinstall advice is the latest installer."""
    from heinzel.modules.system import _repair

    monkeypatch.setattr(_repair, "__version__", "0.9.75")


def tool(tmp_path, *, matches=False, pending=False, record=True, inspect=None):
    prefix = tmp_path / "tool"
    (prefix / "bin").mkdir(parents=True)
    if pending:
        (prefix / ".heinzel-startup-pending").write_text("")
    if record:
        (prefix / ".heinzel-startup-state").write_text("fingerprint\n")
        (prefix / ".heinzel-startup-state").chmod(0o600)
    state = {"matches": matches}

    def clear():
        if state["matches"] and (prefix / ".heinzel-startup-pending").exists():
            (prefix / ".heinzel-startup-pending").unlink()
            return True
        return False

    def fingerprint():
        if inspect is not None:
            raise inspect
        return "other"

    return SimpleNamespace(
        prefix=prefix,
        is_tool=True,
        startup_state_matches=lambda: state["matches"] and not (prefix / ".heinzel-startup-pending").exists(),
        clear_stale_startup_pending=clear,
        startup_fingerprint=fingerprint,
        state=state,
    )


def test_a_matching_installation_needs_nothing(tmp_path):
    assert Continuity(tool(tmp_path, matches=True)).finding() is None


def test_a_stale_marker_is_cleared_automatically(tmp_path):
    installation = tool(tmp_path, matches=True, pending=True)
    continuity = Continuity(installation)
    finding = continuity.finding()
    assert finding is not None
    assert finding.automatic
    assert finding.apply is not None
    assert finding.apply() == "removed the stale marker"
    assert continuity.finding() is None


def test_a_marker_kept_because_the_tool_differs_names_the_update_and_is_not_retried(tmp_path):
    continuity = Continuity(tool(tmp_path, pending=True))
    first = continuity.finding()
    assert first is not None
    assert first.apply is not None
    assert first.apply() == "kept the marker: the tool does not match its verified record"
    second = continuity.finding()
    assert second is not None
    assert (second.apply, second.person) == (None, None)
    assert "`hz system update`" in second.action


def test_no_record_is_reported_with_its_next_step(tmp_path):
    finding = Continuity(tool(tmp_path, record=False)).finding()
    assert finding is not None
    assert (finding.apply, finding.person) == (None, None)
    assert "is missing" in finding.problem
    assert "uvx --from heinzel@latest hz-install" in finding.action


def test_an_unsafe_record_is_reported_and_never_trusted(tmp_path):
    installation = tool(tmp_path)
    (installation.prefix / ".heinzel-startup-state").chmod(0o644)
    finding = Continuity(installation).finding()
    assert finding is not None
    assert finding.apply is None
    assert "not a private file of yours" in finding.problem


def test_a_tool_hz_cannot_inspect_is_reported_with_the_cause(tmp_path):
    finding = Continuity(
        tool(tmp_path, inspect=HeinzelError("foreign interpreter /opt/homebrew/bin/python3"))
    ).finding()
    assert finding is not None
    assert finding.apply is None
    assert "foreign interpreter /opt/homebrew/bin/python3" in finding.problem


@pytest.mark.parametrize(
    ("platform", "stop"),
    [
        ("darwin", "launchctl bootout gui/$(id -u)/io.github.helmut-hoffer-von-ankershoffen.heinzel.daemon"),
        ("linux", "systemctl --user stop hz-daemon.timer hz-daemon.service"),
    ],
)
def test_a_real_difference_is_a_guided_reinstall_in_order(tmp_path, platform, stop):
    finding = Continuity(tool(tmp_path), platform=platform, web_port=lambda: 8737).finding()
    assert finding is not None
    assert finding.apply is None
    assert finding.person is not None
    assert finding.person.instructions == (
        f"In another terminal, run in this order: 1. `{stop}`; 2. `uvx --from heinzel@latest hz-install`; "
        "3. `hz system daemon restart`; 4. `hz ui install --port 8737`."
    )


def test_a_guided_reinstall_looks_again_after_the_person_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(_repair_walk.sys, "platform", "linux")
    installation = tool(tmp_path)
    prompter = ScriptedPrompter()

    def text(_question, default=""):
        installation.state["matches"] = True  # the person ran the commands
        return default

    monkeypatch.setattr(prompter, "text", text)
    repair = LifecycleRepair(checks=(("installation continuity", Continuity(installation).finding),))
    [step] = Walk(prompter, dry_run=False, guided=True).run(repair)
    assert step.outcome == "healthy"
    assert any("Only you can do this: In another terminal" in line for line in prompter.transcript)


def test_without_a_terminal_the_reinstall_is_reported(tmp_path):
    repair = LifecycleRepair(checks=(("installation continuity", Continuity(tool(tmp_path)).finding),))
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(repair)
    assert step.outcome == "needs-you"
    assert "uvx --from heinzel@latest hz-install" in step.detail


# The doctor's continuity row


@pytest.mark.parametrize(
    ("files", "matches", "rows"),
    [
        ((), False, 0),  # `uv tool install` or a fresh test install: hz never recorded it
        ((".heinzel-startup-state",), True, 0),
        ((".heinzel-startup-state",), False, 1),  # changed outside hz
        ((".heinzel-startup-pending",), False, 1),  # a change left its marker
    ],
)
def test_the_continuity_row_is_degraded_only_for_a_recorded_tool_that_differs(tmp_path, files, matches, rows):
    from heinzel import Status
    from heinzel.modules.system import doctor

    for name in files:
        (tmp_path / name).write_text("")
    installation = SimpleNamespace(prefix=tmp_path, is_tool=True, startup_state_matches=lambda: matches)
    kernel = SimpleNamespace(resolve=lambda _type: installation)
    checks = doctor.continuity_checks(kernel)
    assert len(checks) == rows
    if rows:
        assert (checks[0].status, checks[0].fix) == (Status.DEGRADED, "Run `hz system doctor fix`")


def test_a_marker_only_a_reinstall_can_retire_is_offered_as_the_guided_reinstall(tmp_path):
    def unproven(prove):
        del prove
        msg = "mutation-pending.json was kept: the tool is not proven (a file is in no package)"
        raise HeinzelError(msg)

    daemon = SimpleNamespace(
        replaceable_mutation=lambda: True,
        gate_finding=lambda: pytest.fail("not asked"),
        recover_mutation_by_proof=unproven,
    )

    def resolve(port):
        if port is DaemonService:
            return daemon
        if port is Installation:
            return tool(tmp_path)
        raise HeinzelError(port.__name__)  # the web service cannot be read: no `hz ui install` step

    settings = SimpleNamespace(state_dir=tmp_path / "state", data_dir=tmp_path / "data")
    look = lifecycle_repair(SimpleNamespace(resolve=resolve, settings=settings)).checks[0][1]
    proof = look()
    assert proof is not None
    assert proof.automatic
    assert proof.person is None  # the tool is proven first: nothing is installed
    assert proof.apply is not None
    assert proof.apply().startswith("kept the marker: ")
    gates = look()
    assert gates is not None
    assert "a file is in no package" in gates.problem
    assert gates.apply is None
    assert gates.person is not None
    assert "`uvx --from heinzel@latest hz-install`; 3. `hz system daemon restart`." in gates.person.instructions
