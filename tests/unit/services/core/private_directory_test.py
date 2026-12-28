"""An own folder that is only too open is tightened to 0700; foreign, linked or writable folders stay refused."""

import logging
import os
import stat
from contextlib import nullcontext
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.services.core import _private_control as control

pytestmark = pytest.mark.unit


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path.resolve() / "home"
    base.mkdir(mode=0o700)
    return base


@pytest.mark.parametrize("legacy", [0o755, 0o750, 0o711, 0o705])
def test_an_own_folder_that_is_only_readable_by_others_is_tightened_and_used(root, caplog, legacy):
    folder = root / "hz"
    folder.mkdir()
    folder.chmod(legacy)
    with caplog.at_level(logging.INFO, logger="heinzel.kernel._private_control"):
        control.private_write(folder / "proof.json", "kept")
    assert _mode(folder) == 0o700
    assert control.private_read(folder / "proof.json") == "kept"
    (event,) = [record for record in caplog.records if record.getMessage() == "kernel.private_directory.tightened"]
    assert event.__dict__["path"] == str(folder)
    assert event.__dict__["mode"] == f"{legacy:04o}"


def test_a_private_folder_is_left_alone_without_a_repair_event(root, caplog):
    folder = root / "hz"
    folder.mkdir(mode=0o700)
    with caplog.at_level(logging.INFO, logger="heinzel.kernel._private_control"):
        control.private_directory(folder, create=False)
    assert _mode(folder) == 0o700
    assert not [record for record in caplog.records if "tightened" in record.getMessage()]


def test_a_check_without_create_refuses_a_0755_folder_by_name_and_leaves_it_unchanged(root):
    folder = root / "hz"
    folder.mkdir()
    folder.chmod(0o755)
    with pytest.raises(HeinzelError, match="must be owned by you with mode 0700") as refused:
        control.private_directory(folder, create=False)
    assert str(folder) in str(refused.value)
    assert _mode(folder) == 0o755


def test_a_missing_folder_and_its_missing_parents_are_created_owner_only(root):
    folder = root / "state" / "auto-update"
    control.private_directory(folder)
    assert _mode(folder) == 0o700
    assert _mode(folder.parent) == 0o700


@pytest.mark.parametrize("unsafe", [0o775, 0o757, 0o777])
def test_a_folder_others_could_write_to_is_refused_untouched_and_named(root, unsafe):
    folder = root / "hz"
    folder.mkdir()
    folder.chmod(unsafe)
    with pytest.raises(HeinzelError, match="not physically owned and private") as refused:
        control.private_directory(folder)
    assert str(folder) in str(refused.value)
    assert _mode(folder) == unsafe


def test_a_symlinked_folder_is_refused_and_its_target_keeps_its_mode(root):
    target = root / "elsewhere"
    target.mkdir()
    target.chmod(0o755)
    link = root / "hz"
    link.symlink_to(target)
    with pytest.raises(HeinzelError, match="not physically owned and private") as refused:
        control.private_directory(link)
    assert str(link) in str(refused.value)
    assert _mode(target) == 0o755


def test_a_file_in_place_of_the_folder_is_refused_and_named(root):
    path = root / "hz"
    path.write_text("")
    with pytest.raises(HeinzelError, match="not physically owned and private") as refused:
        control.private_directory(path, create=False)
    assert str(path) in str(refused.value)


def test_a_foreign_owned_folder_is_refused_and_named_without_a_repair(root, monkeypatch):
    folder = root / "hz"
    folder.mkdir()
    folder.chmod(0o755)
    stranger = os.getuid() + 4242
    real_lstat, real_fstat = Path.lstat, os.fstat

    def foreign(info: os.stat_result) -> os.stat_result:
        fields = list(info)
        fields[stat.ST_UID] = stranger
        return os.stat_result(fields)

    def lstat(path: Path) -> os.stat_result:
        info = real_lstat(path)
        return foreign(info) if path == folder else info

    folder_inode = real_lstat(folder).st_ino

    def fstat(descriptor: int) -> os.stat_result:
        info = real_fstat(descriptor)
        return foreign(info) if info.st_ino == folder_inode else info

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(control.os, "fstat", fstat)
    with pytest.raises(HeinzelError, match="not physically owned and private") as refused:
        control.private_directory(folder)
    assert str(folder) in str(refused.value)
    monkeypatch.setattr(Path, "lstat", real_lstat)
    with pytest.raises(HeinzelError, match="must be owned by you with mode 0700") as refused:
        control._tighten(folder, repair=True)
    assert str(folder) in str(refused.value)
    assert _mode(folder) == 0o755


def test_an_unsafe_parent_is_refused_and_named(root):
    parent = root / "shared"
    parent.mkdir()
    parent.chmod(0o777)
    try:
        with pytest.raises(HeinzelError, match="not physically owned and private") as refused:
            control.private_directory(parent / "hz")
        assert str(parent) in str(refused.value)
        assert not (parent / "hz").exists()
    finally:
        parent.chmod(0o700)


@pytest.mark.parametrize("held", [b"\xff\xfe\x00", b"", bytes(300)])
def test_a_private_file_is_replaced_whatever_it_held(root, held):
    """A byte that is no text ended the write with a UnicodeDecodeError, so a damaged file could never be replaced."""
    file = root / "hz" / "note.json"
    control.private_write(file, "before")
    file.write_bytes(held)
    control.private_write(file, "after")
    assert control.private_read(file) == "after"


def test_a_private_file_that_others_can_read_or_that_is_a_link_is_still_not_replaced(root):
    file = root / "hz" / "note.json"
    control.private_write(file, "before")
    file.chmod(0o644)
    with pytest.raises(HeinzelError, match="not an owned private regular file"):
        control.private_write(file, "after")
    file.unlink()
    (root / "elsewhere").write_text("theirs")
    file.symlink_to(root / "elsewhere")
    with pytest.raises((HeinzelError, OSError)):
        control.private_write(file, "after")
    assert (root / "elsewhere").read_text() == "theirs"


def test_two_that_make_the_same_folder_at_once_both_get_it(root, monkeypatch):
    folder, make = root / "runs", Path.mkdir

    def made_twice(path, **how):
        make(path, **how)  # the other one was a moment faster
        make(path, **how)

    monkeypatch.setattr(Path, "mkdir", made_twice)
    control.private_directory(folder)
    assert _mode(folder) == 0o700


@pytest.mark.parametrize(("mode", "refused"), [(0o700, False), (0o777, True)])
def test_a_folder_another_thread_makes_in_the_same_moment_is_taken_and_checked(root, monkeypatch, mode, refused):
    makes = Path.mkdir

    def second(self, *args, **more):
        makes(self, *args, **more)  # the other thread
        self.chmod(mode)
        makes(self, *args, **more)

    monkeypatch.setattr(Path, "mkdir", second)
    with pytest.raises(HeinzelError) if refused else nullcontext():
        control.private_directory(root / "runs")


@pytest.fixture
def replaced(tmp_path, monkeypatch):
    """A private file that is replaced between a reader's open and its look, `left` times."""
    path, real, left = tmp_path / "own" / "notes.json", os.fstat, [0]
    control.private_write(path, "before")

    def looks(descriptor):
        if left[0] and os.path.samestat(real(descriptor), path.lstat()):
            left[0] -= 1
            other = path.with_name("next")
            other.touch(mode=0o600)
            other.write_text("after")
            other.replace(path)
        return real(descriptor)

    monkeypatch.setattr(control.os, "fstat", looks)
    return path, left


def test_a_file_replaced_under_the_reader_is_opened_again(replaced):
    path, left = replaced
    left[0] = 1
    assert control.private_read(path) == "after"
    assert not left[0], "it was replaced under the reader"


def test_a_file_that_never_stays_is_refused_in_the_end(replaced):
    path, left = replaced
    left[0] = 1000
    with pytest.raises(HeinzelError, match="not an owned private regular file"):
        control.private_read(path)


def test_a_file_with_a_second_name_is_refused_at_once(replaced):
    path, _ = replaced
    path.with_name("other").hardlink_to(path)
    with pytest.raises(HeinzelError, match="not an owned private regular file"):
        control.private_read(path)
