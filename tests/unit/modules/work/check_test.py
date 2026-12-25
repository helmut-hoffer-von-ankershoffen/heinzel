"""`hz work check`: a preview behind a flag, plain on other systems, and clear when the boundary does not hold."""

import json
import logging
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest

from heinzel import HeinzelError
from heinzel.modules import work
from heinzel.modules.work import _adapter_macos as macos
from heinzel.modules.work import _proof
from heinzel.modules.work._promises import ALL, PROMISES, Told
from heinzel.testing import cli_error_message

pytestmark = pytest.mark.unit

ALLOWED = {act for promise in PROMISES if promise.allowed for act in promise.acts + promise.unseen}


@pytest.fixture
def tried(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """A Mac on which the stand-in gets these answers; nothing is started."""
    program = tmp_path / "sandbox-exec"
    program.write_text("")
    program.chmod(0o700)
    version = tmp_path / "version.plist"
    version.write_text(
        "<plist version='1.0'><dict><key>ProductVersion</key><string>27.2</string>"
        "<key>ProductBuildVersion</key><string>26A1</string></dict></plist>"
    )
    told = SimpleNamespace(inside={act: "done" if act in ALLOWED else "refused" for act in ALL}, stop="", scenes=0)

    class Scene:
        def __init__(self, toolchains: Sequence[Path]) -> None:
            told.toolchains = tuple(toolchains)

        def __enter__(self) -> Self:
            told.scenes += 1
            return self

        def __exit__(self, *_: object) -> None: ...

        def outside(self, acts: Iterable[str]) -> Told:
            return Told(dict.fromkeys(acts, "done"))

        def inside(self, acts: Iterable[str], own: Mapping[str, str], launch: object) -> Told:
            assert callable(launch)
            assert isinstance(own, Mapping)
            return Told({act: told.inside[act] for act in acts}, stop=told.stop)

    monkeypatch.setenv("HZ_FEATURES", work.FEATURE)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(macos, "SANDBOX", str(program))
    monkeypatch.setattr(macos, "VERSION", version)
    monkeypatch.setattr(_proof, "Scene", Scene)
    return told


def test_without_the_flag_nothing_is_tried(hz, tried, monkeypatch):
    monkeypatch.delenv("HZ_FEATURES")
    result = hz("work", "check")
    assert result.exit_code == 1
    assert "hz system config set hz.features" in (cli_error_message(result) or "")
    assert tried.scenes == 0


def test_on_another_system_it_says_plainly_that_there_is_no_boundary(hz, tried, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    result = hz("work", "check")
    assert result.exit_code == 1
    assert "Work sessions need macOS" in (cli_error_message(result) or "")
    assert tried.scenes == 0


def test_all_of_hz_s_own_folders_are_private(tmp_path, monkeypatch):
    kinds = ("state", "data", "cache", "log", "config")
    settings = SimpleNamespace(**{f"{kind}_dir": tmp_path / kind for kind in kinds})
    monkeypatch.setattr(work, "user_config_dir", lambda: settings.config_dir)
    assert set(work._boundaries(settings)._private) == {tmp_path / kind for kind in kinds}


def test_a_boundary_that_holds_is_reported_for_this_mac_and_this_hz(hz, tried, caplog):
    with caplog.at_level(logging.INFO):
        result = hz("work", "check")
    assert result.exit_code == 0
    report = json.loads(result.output)
    assert (report["holds"], report["fix"], report["system"]) == (True, "", "27.2 (26A1)")
    assert report["rules"] == macos.rules_digest(0)
    assert [finding["name"] for finding in report["findings"]] == [*(promise.name for promise in PROMISES), "Stop"]
    assert tried.scenes == 2
    assert "work.boundary.proof" in caplog.text


def test_one_way_out_is_enough_to_say_no_and_to_say_which(hz, tried):
    tried.inside["speak to launchd"] = "done"
    result = hz("work", "check", json=False)
    assert result.exit_code == 1
    assert "does not hold" in result.output
    assert "launchd" in result.output
    assert "hz system update" in result.output


def test_a_stop_that_leaves_somebody_is_no_boundary(hz, tried):
    tried.stop = "a child that left its group outlived the stop"
    result = hz("work", "check")
    assert result.exit_code == 1
    assert json.loads(result.output)["findings"][-1]["name"] == "Stop"


# A pass counts for exactly what was tried


@pytest.fixture
def program(tmp_path: Path) -> macos.Program:
    path = tmp_path / "program"
    path.write_text("one")
    return macos.Program(path, "1.0")


class Launched:
    """Notes what was started inside the boundary."""

    def __init__(self) -> None:
        self.paths: list[Path] = []

    def __call__(self, _: object, path: Path, *__: object, **___: object) -> None:
        self.paths.append(path)


def folders(*toolchains: Path) -> Any:
    """Stands in for a boundary with these toolchains; what `checked` refuses is tested in boundary_test.py."""
    return SimpleNamespace(checked=lambda _: SimpleNamespace(toolchains=toolchains))


def another_hz(monkeypatch: pytest.MonkeyPatch, _: Path) -> None:
    monkeypatch.setattr(_proof, "__version__", "99.0")


def another_system(_: pytest.MonkeyPatch, place: Path) -> None:
    version = place / "version.plist"
    version.write_text(version.read_text().replace("26A1", "26A2"))


def other_rules(monkeypatch: pytest.MonkeyPatch, _: Path) -> None:
    monkeypatch.setattr(macos, "LAUNCHER", macos.LAUNCHER + "\n")


def other_bytes(_: pytest.MonkeyPatch, place: Path) -> None:
    (place / "program").write_text("two")


@pytest.mark.parametrize("change", [another_hz, another_system, other_rules, other_bytes])
def test_a_pass_counts_until_something_it_was_made_for_changes(change, tried, program, monkeypatch, tmp_path):
    launched = Launched()
    boundaries = _proof.Boundaries((), {}, launched)
    boundaries.start(folders(), program, [])
    boundaries.start(folders(), program, [])
    assert tried.scenes == 2, "one proof is two scenes"
    change(monkeypatch, tmp_path)
    boundaries.start(folders(), program, [])
    assert tried.scenes == 4
    assert launched.paths == [program.path.resolve()] * 3


def test_another_version_path_or_toolchain_needs_a_proof_of_its_own(tried, program, tmp_path):
    boundaries = _proof.Boundaries((), {}, Launched())
    (tmp_path / "copy").write_text("one")
    for number, (tools, asked) in enumerate(
        [
            ((), program),
            ((), macos.Program(program.path, "1.1")),
            ((), macos.Program(tmp_path / "copy", "1.0")),
            ((tmp_path,), program),
        ],
        1,
    ):
        boundaries.start(folders(*tools), asked, [])
        assert (tried.scenes, tried.toolchains) == (2 * number, tools)


def test_a_pass_belongs_to_one_hz_process(tried, program):
    for scenes in (2, 4):
        _proof.Boundaries((), {}, Launched()).start(folders(), program, [])
        assert tried.scenes == scenes


def test_no_pass_no_start_and_the_next_try_proves_again(tried, program):
    launched = Launched()
    boundaries = _proof.Boundaries((), {}, launched)
    tried.inside["read"] = "done"
    for scenes in (2, 4):
        with pytest.raises(HeinzelError, match=r"does not hold on this Mac: .*“read” got through"):
            boundaries.start(folders(), program, [])
        assert tried.scenes == scenes
    assert launched.paths == []


def test_a_program_that_changes_during_the_proof_is_not_started(tried, program, monkeypatch):
    launched = Launched()
    judge = _proof.judge

    def meanwhile(*told: Told) -> object:
        program.path.write_text("another")
        return judge(*told)

    monkeypatch.setattr(_proof, "judge", meanwhile)
    with pytest.raises(HeinzelError, match="changed while hz proved the boundary"):
        _proof.Boundaries((), {}, launched).start(folders(), program, [])
    assert launched.paths == []


def test_no_program_no_proof(tried, tmp_path):
    with pytest.raises(HeinzelError, match="there is no program"):
        _proof.Boundaries((), {}, Launched()).start(folders(), macos.Program(tmp_path / "none", "1"), [])
    assert tried.scenes == 0


def test_a_scene_that_cannot_be_made_is_no_proof(tried, program, monkeypatch):
    def full(_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_proof, "Scene", full)
    with pytest.raises(HeinzelError, match=r"could not run on this Mac .*No space left"):
        _proof.Boundaries((), {}, Launched()).start(folders(), program, [])
