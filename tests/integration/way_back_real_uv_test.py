"""An update by hand that uv can't finish leaves the old version whole and at work (ADR 0116): real uv, offline.

Before, `hz system update` had no copy: when uv gave up half way, because something kept writing compiled code into the
tool, hz was not installed any more. Stand-in wheels in temporary folders, as in `auto_update_real_uv_test.py`.
"""

import errno
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import DaemonHandoverPlan, DaemonHandoverRequest, ReleaseSource
from heinzel.modules.system import _render
from heinzel.modules.system.updater import _room, _update_back
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import ToolSnapshot, environment_versions
from heinzel.modules.system.updater._update import UpdateService
from heinzel.modules.system.updater._update_back import Copy
from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import (  # noqa: F401 - fixtures
    COMPILING,
    apply,
    needs_uv,
    original_python,
    release,
    tool,
)

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]


class Lifecycle:
    """The daemon's part of an update: `open` while no job may start."""

    def __init__(self) -> None:
        self.open, self.asked = False, False

    def mutation(self, checkpoint, rollback_identity):
        @contextmanager
        def guard():
            self.open, self.checkpoint_matched = True, checkpoint()
            self.original = rollback_identity()
            self.identity = rollback_identity
            yield self
            self.open = False

        return guard()

    def capture(self) -> DaemonHandoverPlan:
        return DaemonHandoverPlan(active=True, platform="darwin", unit_signature="unit")

    def record_added(self, _constraints: tuple[str, ...], _options: object) -> None:
        pass

    def verified_complete(self, generation: str) -> None:
        assert len(generation) == 64

    def finish_unproven(self, _plan: DaemonHandoverPlan, *, restart: bool) -> DaemonHandoverRequest:
        self.open = False
        return DaemonHandoverRequest(requested=False, reason=f"a stand-in, restart {restart}")

    def finish_without_handover(self) -> None:
        self.open = False

    def abort_unchanged(self) -> None:
        if self.identity() != self.original:
            msg = "The installation identity changed."
            raise HeinzelError(msg)
        self.open = False

    def request(self, _plan: DaemonHandoverPlan) -> DaemonHandoverRequest:
        self.asked = True
        return DaemonHandoverRequest(requested=False, reason="a stand-in")


class ByHand:
    """`hz system update` of the installed tool, and what is there afterwards."""

    def __init__(self, installation, folder) -> None:
        self.installation, self.folder, self.lifecycle = installation, folder, Lifecycle()
        self.state = folder / "state"
        self.state.mkdir(mode=0o700)
        self.runs: list[list[str]] = []
        self.real = installation._runner

    def uv(self, *outcomes) -> None:
        """Let the next installs end as `outcomes` say, one each: a function of the real run, None for the real run."""
        left = list(outcomes)

        def runner(command, environment=None):
            if command[1:3] != ["tool", "install"]:
                return self.real(command, environment)
            self.runs.append(command)
            outcome = left.pop(0) if left else None
            return self.real(command, environment) if outcome is None else outcome(command, environment)

        self.installation._runner = runner

    def update(self):
        service = UpdateService(
            self.installation,
            Releases(),
            lifecycle=self.lifecycle,  # type: ignore[arg-type] - what an update uses of it
            home=self.folder / "home",
            state=FileInstallationState(self.state),
        )
        return service.update(current="1.0.0")

    def versions(self) -> list[str]:
        found = environment_versions(self.installation.prefix)
        return [found.get(name, "gone") for name in ("heinzel", "heinzel-clock", "fakedep")]

    def starts(self) -> str:
        """What the installed `hz` command says, as a person runs it."""
        command = [self.folder / "bin/hz"]
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=scaled(60))
        return done.stdout.strip() or done.stderr

    def nothing_left(self) -> None:
        assert not self.lifecycle.open  # jobs start again
        assert self.installation.startup_state_matches()
        assert not list(self.state.glob("auto-update/before-update*"))
        assert not list(self.state.glob("auto-update/after-update*"))


class Releases(ReleaseSource):
    """The release source: 2.0.0 is the newest."""

    def latest_version(self, timeout: float) -> str:
        return "2.0.0"

    def highest_version(self, timeout: float, *, prereleases: bool = False) -> str:
        return "2.0.0"


@pytest.fixture
def by_hand(tool, tmp_path, monkeypatch):  # noqa: F811 - the imported fixture
    case = ByHand(tool, tmp_path)

    def hz(*args):
        found = environment_versions(tool.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n == "heinzel-clock"])

    monkeypatch.setattr(tool, "hz", hz)
    monkeypatch.setattr(_update_back, "AGAIN", (0.01, 0.01))
    return case


NOT_EMPTY = "error: failed to remove directory `/tool/lib/x`: Directory not empty (os error 66)"


def half(case: ByHand):
    """uv took the old hz out and then gave up: what stayed doesn't start."""

    def run(command, environment):
        assert case.versions() == ["1.0.0"] * 3  # each try starts from the whole old version
        case.real(command, environment)
        for path in case.installation.prefix.glob("lib/python*/site-packages/heinzel*"):
            shutil.rmtree(path)
        return subprocess.CompletedProcess(command, 2, "", NOT_EMPTY)

    return run


def gone(case: ByHand):
    """uv could not finish a new environment, and took the whole folder away."""

    def run(command, _environment):
        assert case.versions() == ["1.0.0"] * 3
        shutil.rmtree(case.installation.prefix)
        return subprocess.CompletedProcess(command, 2, "", "error: No space left on device (os error 28)")

    return run


def stopped(case: ByHand):
    """uv took too long, with half of its work done."""

    def run(command, environment):
        half(case)(command, environment)
        msg = "`uv` did not finish within 900s."
        raise HeinzelError(msg)

    return run


def test_uv_that_gives_up_half_way_is_tried_twice_more_from_the_old_version(by_hand):
    by_hand.uv(half(by_hand), gone(by_hand))
    result = by_hand.update()
    assert result.updated
    assert len(by_hand.runs) == 3
    assert by_hand.versions()[:2] == ["2.0.0", "2.0.0"]
    assert by_hand.starts() == "heinzel 2.0.0"
    by_hand.nothing_left()


@pytest.mark.parametrize(
    ("gives_up", "why"), [(half, "Directory not empty"), (gone, "No space left"), (stopped, "did not finish")]
)
def test_after_the_third_time_the_old_version_is_back_and_at_work(by_hand, gives_up, why):
    receipt = (by_hand.installation.prefix / "uv-receipt.toml").read_bytes()
    by_hand.uv(*[gives_up(by_hand)] * 3)
    with pytest.raises(HeinzelError, match=why) as failed:
        by_hand.update()
    assert "hz 1.0.0 and its plugins were put back as they were." in str(failed.value)
    assert "recovery is required" not in str(failed.value)
    assert len(by_hand.runs) == 3
    assert by_hand.versions() == ["1.0.0"] * 3
    assert by_hand.starts() == "heinzel 1.0.0"
    assert (by_hand.installation.prefix / "uv-receipt.toml").read_bytes() == receipt
    by_hand.nothing_left()
    by_hand.uv()
    assert by_hand.update().updated  # and the next update goes through
    by_hand.nothing_left()


def test_where_uv_changed_nothing_nothing_is_tried_again_or_put_back(by_hand):
    before = {path: path.lstat().st_ctime_ns for path in by_hand.installation.prefix.rglob("*")}
    by_hand.uv(lambda command, _env: subprocess.CompletedProcess(command, 2, "", "error: Failed to fetch: no network"))
    with pytest.raises(HeinzelError, match="The original installation remains unchanged"):
        by_hand.update()
    assert len(by_hand.runs) == 1
    after = {path: path.lstat().st_ctime_ns for path in by_hand.installation.prefix.rglob("*")}
    assert {path: when for path, when in after.items() if path.is_file()} == {
        path: when for path, when in before.items() if path.is_file()
    }
    by_hand.nothing_left()


def out_of_space(monkeypatch, *, seen: bool) -> None:
    """A disk that is as good as full; where it isn't `seen` before, the copy meets the end of it half way."""
    free = 1000 if seen else 10**12
    monkeypatch.setattr(_room.shutil, "disk_usage", lambda _path: SimpleNamespace(free=free))
    copied, copy = [], shutil.copyfile

    def full(source, target, **options):
        copied.append(source)
        if len(copied) > 5:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(target))
        return copy(source, target, **options)

    if not seen:
        monkeypatch.setattr(shutil, "copyfile", full)


@pytest.mark.parametrize("seen", [True, False])
def test_without_space_for_the_copy_nothing_happens_and_one_sentence_says_why(by_hand, monkeypatch, seen):
    """60 MB were free, hz had 119: a message of 104,356 characters, and half a copy on a full disk."""
    out_of_space(monkeypatch, seen=seen)
    before = {path: path.lstat().st_ctime_ns for path in by_hand.installation.prefix.rglob("*") if path.is_file()}
    by_hand.uv()
    with pytest.raises(HeinzelError) as failed:
        by_hand.update()
    told = (
        r"The disk has too little space for the copy of hz that an update keeps to go back to: [1-9]\d* MB are needed "
        r"and \d+ MB are free, so nothing was changed\."
        if seen
        else r"The disk ran full while hz was copied to have something to go back to, which takes [1-9]\d* MB, so the "
        r"half copy was deleted and nothing was changed\."
    )
    assert re.fullmatch(told, str(failed.value))
    assert by_hand.runs == []
    assert {path: path.lstat().st_ctime_ns for path in before} == before
    assert by_hand.starts() == "heinzel 1.0.0"
    by_hand.nothing_left()
    assert not list((by_hand.state / "auto-update").iterdir())


def test_an_automatic_update_without_space_leaves_nothing_either(tool, tmp_path, monkeypatch):  # noqa: F811
    folder = tmp_path / "state"
    for seen in (True, False):
        with monkeypatch.context() as patch:
            out_of_space(patch, seen=seen)
            with pytest.raises(_room.NoRoomError):
                apply(tool, tmp_path, starts=lambda _version: pytest.fail("nothing was installed to try"))
        assert not list(folder.iterdir())
        assert environment_versions(tool.prefix)["heinzel"] == "1.0.0"
        assert tool.startup_state_matches()
    assert apply(tool, tmp_path, starts=True).updated  # once there is room


def on_another_disk(monkeypatch, name: str) -> None:
    """The folder `name` for the copy is on another disk than hz, as with a state folder of one's own."""
    real = Path.stat

    def stat(self, **options):
        info = real(self, **options)
        return os.stat_result((*info[:2], info.st_dev + 1, *info[3:])) if self.name == name else info

    monkeypatch.setattr(Path, "stat", stat)


def test_with_the_state_folder_on_another_disk_an_update_by_hand_goes_on_without_a_copy(by_hand, monkeypatch):
    with monkeypatch.context() as patch:
        on_another_disk(patch, "auto-update")
        by_hand.uv()
        result = by_hand.update()
    assert result.updated
    assert result.message.splitlines()[-1] == (
        "This update had no copy to go back to, because hz's state folder (HZ_STATE_DIR) is on another disk than hz."
    )
    assert ("Way back", "none, hz's state folder is on another disk than hz") in [
        row[1:] for row in _render.update_rows(result)
    ]
    assert by_hand.starts() == "heinzel 2.0.0"
    by_hand.nothing_left()


def test_by_itself_an_update_waits_there_and_names_the_true_reason(tool, tmp_path, monkeypatch):  # noqa: F811
    on_another_disk(monkeypatch, "state")
    with pytest.raises(_room.OtherDiskError) as failed:
        apply(tool, tmp_path, starts=lambda _version: pytest.fail("nothing was installed to try"))
    assert "(HZ_STATE_DIR) is on another disk than hz" in str(failed.value)
    assert "plugin" not in str(failed.value)
    assert environment_versions(tool.prefix)["heinzel"] == "1.0.0"
    assert tool.startup_state_matches()


def test_a_new_version_that_does_not_start_is_put_back(by_hand, monkeypatch):
    said = by_hand.installation.hz

    def hz(*args):
        if args == ("--version",) and by_hand.versions()[0] == "2.0.0":
            msg = "`hz --version` failed after the change"
            raise HeinzelError(msg)
        return said(*args)

    monkeypatch.setattr(by_hand.installation, "hz", hz)
    with pytest.raises(HeinzelError, match="doesn't start"):
        by_hand.update()
    assert by_hand.starts() == "heinzel 1.0.0"
    by_hand.nothing_left()


def test_an_update_whose_process_dies_leaves_the_copy_the_next_start_puts_back(by_hand, monkeypatch):
    class Dead(BaseException):
        """Nothing after it runs."""

    def dies(*_args):
        raise Dead

    by_hand.uv(*[half(by_hand)] * 3)
    monkeypatch.setattr(UpdateService, "_back", dies)
    monkeypatch.setattr(Copy, "discard", dies)
    monkeypatch.setattr(Copy, "again", lambda _self: None)
    monkeypatch.setattr(_update_back, "AGAIN", ())
    with pytest.raises(Dead):
        by_hand.update()
    assert by_hand.versions()[0] == "gone"
    monkeypatch.undo()
    folder = by_hand.state / "auto-update"
    left = ToolSnapshot(by_hand.installation.prefix, folder / "before-update", folder / "after-update")
    assert left.expected() == "2.0.0"  # so an hz that is neither is known to be a person's
    assert ToolSnapshot.recover_interrupted(by_hand.installation, by_hand.state / "auto-update")
    assert by_hand.versions() == ["1.0.0"] * 3
    assert by_hand.starts() == "heinzel 1.0.0"


@pytest.mark.parametrize("processes", [1, 4])
def test_whatever_is_written_meanwhile_hz_is_there_and_starts(by_hand, processes):
    """More than any real computer writes; whether the update gets through is uv's luck, that hz stays is not."""
    writers = [
        subprocess.Popen([sys.executable, "-c", COMPILING, by_hand.installation.prefix], stdout=subprocess.PIPE)
        for _ in range(processes)
    ]
    try:
        for writer in writers:
            assert writer.stdout is not None
            assert writer.stdout.readline() == b"compiling\n"
        try:
            version = "2.0.0" if by_hand.update().updated else "1.0.0"
        except HeinzelError:
            version = "1.0.0"
    finally:
        for writer in writers:
            writer.kill()
            writer.communicate(timeout=scaled(10))
    assert by_hand.versions()[:2] == [version, version]
    assert by_hand.starts() == f"heinzel {version}"
    assert not by_hand.lifecycle.open
    assert not list(by_hand.state.glob("auto-update/before-update*"))
