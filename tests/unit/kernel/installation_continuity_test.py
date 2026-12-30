"""Continuity checks use only temporary files and never start the installed interpreter."""

import os
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation
from heinzel.kernel.install import _installation, _installation_continuity
from heinzel.services.install import _continuity_restart
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


@pytest.fixture
def tool(tmp_path):
    prefix = tmp_path / "tools" / "heinzel"
    scripts = prefix / "bin"
    scripts.mkdir(parents=True)
    (scripts / "hz").write_text("entrypoint")
    bin_dir = tmp_path / "installed-bin"
    bin_dir.mkdir()
    (bin_dir / "hz").symlink_to(scripts / "hz")
    (prefix / "uv-receipt.toml").write_text(
        '[tool]\nrequirements = [{ name = "heinzel" }]\nentrypoints = [{ name = "hz", install-path = '
        + repr(str(bin_dir / "hz"))
        + " }]\n"
    )
    package = prefix / "lib" / "site-packages" / "example"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("initial package")
    return Installation(Progress(), prefix=prefix, uv="unused")


def _record(tool):
    tool.record_startup_state(expected=tool.startup_fingerprint())


def test_record_requires_an_exact_verified_generation(tool):
    _record(tool)
    expected = tool.startup_fingerprint()
    prior = (tool.prefix / ".heinzel-startup-state").read_bytes()
    (tool.prefix / "bin/hz").write_text("changed after caller checks")
    with pytest.raises(HeinzelError, match="verified generation"):
        tool.record_startup_state(expected=expected)
    assert (tool.prefix / ".heinzel-startup-state").read_bytes() == prior
    assert not tool.startup_state_matches()
    with pytest.raises(TypeError):
        tool.record_startup_state()
    for invalid in ("", "a" * 63, "A" * 64, "g" * 64):
        with pytest.raises(HeinzelError, match="fingerprint is invalid"):
            tool.record_startup_state(expected=invalid)


def test_generation_change_after_pending_marker_refuses_commit(tool, monkeypatch):
    expected = tool.startup_fingerprint()
    original = _installation_continuity.fingerprint
    calls = []

    def changed_after_first(prefix, authority):
        result = original(prefix, authority)
        calls.append(1)
        if len(calls) == 1:
            (tool.prefix / "bin/hz").write_text("changed after first capture")
        return result

    monkeypatch.setattr(_installation_continuity, "fingerprint", changed_after_first)
    with pytest.raises(HeinzelError, match="changed before recording"):
        tool.record_startup_state(expected=expected)
    assert (tool.prefix / ".heinzel-startup-pending").exists()
    assert not tool.startup_state_matches()


def test_missing_evidence_never_seeds_and_verified_change_can_be_recorded(tool, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("inspection executed code"))
    state = tool.prefix / ".heinzel-startup-state"
    assert not tool.startup_state_matches()
    assert not state.exists()
    first = tool.startup_fingerprint()
    assert first == tool.startup_fingerprint()
    _record(tool)
    assert state.stat().st_mode & 0o777 == 0o600
    assert tool.startup_state_matches()
    package = tool.prefix / "lib/site-packages/example/__init__.py"
    package.write_text("changed package")
    assert not tool.startup_state_matches()
    assert tool.startup_fingerprint() != first
    _record(tool)  # A caller must first verify this mutation independently.
    assert tool.startup_state_matches()
    package.unlink()
    assert not tool.startup_state_matches()


def test_destination_verification_accepts_canonical_paths_and_aliases(tool, tmp_path):
    store = tool.prefix.parent
    binary = tmp_path / "installed-bin"
    tool.verify_tool_destination(store, binary)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    tool.verify_tool_destination(alias / "tools", alias / "installed-bin")
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(HeinzelError, match="does not match"):
        tool.verify_tool_destination(other, binary)
    with pytest.raises(HeinzelError, match="does not match"):
        tool.verify_tool_destination(store, other)
    with pytest.raises(HeinzelError, match="does not match"):
        tool.verify_tool_destination(store, tmp_path / "missing")


def test_receipt_queries_accept_alias_but_continuity_requires_physical_prefix(tool, tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    aliased = Installation(Progress(), prefix=alias / "tools/heinzel", uv="unused")
    assert aliased.requirements() == tool.requirements()
    assert aliased.core_pin() == tool.core_pin()
    assert aliased.plugin_pins() == tool.plugin_pins()
    with pytest.raises(HeinzelError, match="physical path"):
        aliased.startup_fingerprint()


def test_bytecode_is_excluded_but_startup_and_receipt_changes_are_not(tool):
    _record(tool)
    cache = tool.prefix / "lib/site-packages/example/__pycache__"
    cache.mkdir()
    (cache / "module.pyc").write_bytes(b"generated")
    assert tool.startup_state_matches()
    (cache / "unexpected.py").write_text("not bytecode")
    assert not tool.startup_state_matches()
    (cache / "unexpected.py").unlink()
    (cache / "module.pyc").unlink()
    cache.rmdir()
    assert tool.startup_state_matches()
    (tool.prefix / "lib/site-packages/startup.pth").write_text("startup")
    assert not tool.startup_state_matches()
    (tool.prefix / "lib/site-packages/startup.pth").unlink()
    assert tool.startup_state_matches()
    with (tool.prefix / "uv-receipt.toml").open("a") as receipt:
        receipt.write("\n# changed receipt\n")
    assert not tool.startup_state_matches()


@pytest.mark.parametrize("name", ["example/evil.pyc", "evil.pyc", "example/evil.pyo"])
def test_a_compiled_module_without_a_source_counts_like_any_other_file(tool, name):
    """Python loads it as a module of its own, and never writes one there by itself."""
    _record(tool)
    foreign = tool.prefix / "lib/site-packages" / name
    foreign.write_bytes(b"code")
    assert not tool.startup_state_matches()
    _record(tool)
    assert tool.startup_state_matches()
    foreign.write_bytes(b"other code")
    assert not tool.startup_state_matches()


@pytest.mark.parametrize("unsafe", ["symlink", "mode", "hardlink", "malformed"])
def test_unsafe_record_is_not_evidence(tool, tmp_path, unsafe):
    _record(tool)
    record = tool.prefix / ".heinzel-startup-state"
    if unsafe == "symlink":
        record.unlink()
        record.symlink_to(tmp_path / "external")
    elif unsafe == "mode":
        record.chmod(0o644)
    elif unsafe == "hardlink":
        os.link(record, tmp_path / "copy")
    else:
        record.write_text("bad")
    assert not tool.startup_state_matches()


def test_unowned_shim_and_unsafe_links_fail_closed(tool, tmp_path):
    _record(tool)
    shim = tmp_path / "installed-bin/hz"
    shim.unlink()
    assert not tool.startup_state_matches()
    with pytest.raises(HeinzelError):
        tool.startup_fingerprint()
    shim.symlink_to(tool.prefix / "bin/hz")
    (tool.prefix / "lib/site-packages/external").symlink_to(tmp_path)
    assert not tool.startup_state_matches()
    with pytest.raises(HeinzelError, match="external link"):
        tool.startup_fingerprint()


@pytest.mark.parametrize(
    "target_name", ["module.pyc", "module.pyo", ".heinzel-startup-state", ".heinzel-startup-pending"]
)
def test_links_cannot_hide_excluded_content(tool, target_name):
    target = tool.prefix / target_name
    target.write_bytes(b"inert")
    (tool.prefix / "lib/site-packages/example/startup.pth").symlink_to(target)
    with pytest.raises(HeinzelError, match="excluded continuity or bytecode"):
        tool.startup_fingerprint()


def test_interpreter_external_link_is_content_bound_without_execution(tool, tmp_path):
    interpreter = tmp_path / "python"
    assert not interpreter.exists()
    assert not interpreter.is_symlink()
    interpreter.write_bytes(b"ordinary fixture file")
    (tool.prefix / "bin/python").symlink_to(interpreter)
    _record(tool)
    assert tool.startup_state_matches()
    assert interpreter.resolve().is_relative_to(tmp_path.resolve())
    assert not interpreter.samefile(sys.executable)
    assert not interpreter.samefile(sys._base_executable)
    interpreter.write_bytes(b"different fixture")
    assert not tool.startup_state_matches()
    assert interpreter.resolve().is_relative_to(tmp_path.resolve())
    assert not interpreter.samefile(sys.executable)
    assert not interpreter.samefile(sys._base_executable)
    interpreter.unlink()
    assert not tool.startup_state_matches()


def test_oversized_observation_is_refused_without_writing_evidence(tool, monkeypatch):
    expected = tool.startup_fingerprint()
    monkeypatch.setattr(_installation_continuity, "_MAX_BYTES", 1)
    with pytest.raises(HeinzelError, match="oversized"):
        tool.record_startup_state(expected=expected)
    assert not (tool.prefix / ".heinzel-startup-state").exists()


@pytest.mark.parametrize("unsafe", ["large", "writable", "symlink"])
def test_receipt_reads_refuse_oversize_or_unsafe_files(tool, tmp_path, monkeypatch, unsafe):
    receipt = tool.prefix / "uv-receipt.toml"
    target = tool._tool_target()
    if unsafe == "large":
        monkeypatch.setattr(_installation, "_MAX_RECEIPT_BYTES", 16)
    elif unsafe == "writable":
        receipt.chmod(0o666)
    else:
        outside = tmp_path / "receipt"
        receipt.rename(outside)
        receipt.symlink_to(outside)
    with pytest.raises((OSError, ValueError)):
        tool.requirements()
    with pytest.raises(HeinzelError):
        tool.startup_fingerprint()
    with pytest.raises(HeinzelError):
        tool._owned_tool_links(target)
    assert not tool.startup_state_matches()


def test_receipt_growth_during_read_is_detected(tool, monkeypatch):
    receipt = tool.prefix / "uv-receipt.toml"
    read = os.read
    called = False

    def changing(fd, size):
        nonlocal called
        chunk = read(fd, size)
        if not called:
            called = True
            with receipt.open("a") as output:
                output.write("# changed\n")
        return chunk

    monkeypatch.setattr(os, "read", changing)
    with pytest.raises(ValueError, match="changed during inspection"):
        tool.requirements()


@pytest.mark.parametrize("relative", ["lib", "lib/site-packages/example/__init__.py", "bin/hz"])
@pytest.mark.parametrize("mode", [0o020, 0o002])
def test_writable_nested_content_is_refused(tool, relative, mode):
    path = tool.prefix / relative
    path.chmod(path.stat().st_mode | mode)
    assert not tool.startup_state_matches()
    with pytest.raises(HeinzelError, match="unsafe ownership or permissions"):
        tool.startup_fingerprint()


def test_foreign_owner_and_writable_external_python_are_refused(tool, tmp_path, monkeypatch):
    sample = (tool.prefix / "bin/hz").stat()
    monkeypatch.setattr(os, "getuid", lambda: sample.st_uid + 10000)
    with pytest.raises(HeinzelError, match="unsafe ownership"):
        _installation_continuity._owned(sample)
    monkeypatch.undo()
    python = tmp_path / "python"
    assert not python.exists()
    assert not python.is_symlink()
    python.write_bytes(b"fixture")
    assert python.resolve().is_relative_to(tmp_path.resolve())
    assert not python.samefile(sys.executable)
    assert not python.samefile(sys._base_executable)
    python.chmod(0o666)
    (tool.prefix / "bin/python").symlink_to(python)
    with pytest.raises(HeinzelError, match="unsafe ownership or permissions"):
        tool.startup_fingerprint()
    assert python.resolve().is_relative_to(tmp_path.resolve())
    assert not python.samefile(sys.executable)
    assert not python.samefile(sys._base_executable)
    python.chmod(0o644)
    tmp_path.chmod(0o777)
    with pytest.raises(HeinzelError, match="interpreter directory") as refused:
        tool.startup_fingerprint()
    # The refusal names the folder and the fix (bead c2s.1: Homebrew's admin-writable folders).
    assert str(tmp_path.resolve()) in str(refused.value)
    assert "uv tool install --reinstall --managed-python heinzel" in str(refused.value)
    assert "hz system plugin restore" in str(refused.value)  # a reinstall drops the plugins: the restore adds them


def test_an_interpreter_that_cannot_be_verified_names_its_cause_and_the_fix(tool, tmp_path):
    python = tmp_path / "python"
    python.write_bytes(b"fixture")
    python.chmod(0o644)  # not executable
    (tool.prefix / "bin/python").symlink_to(python)
    with pytest.raises(HeinzelError, match="is not executable") as refused:
        _installation_continuity.external_python(python.resolve())
    text = str(refused.value)
    assert str(python.resolve()) in text
    assert "uv tool install --reinstall --python-preference only-managed heinzel" in text
    assert "hz system plugin restore" in text
    inside = tool.prefix / "bin/python3"
    inside.write_bytes(b"fixture")
    inside.chmod(0o755)
    (tool.prefix / "bin/python").unlink()
    (tool.prefix / "bin/python").symlink_to(inside)
    with pytest.raises(HeinzelError, match="is inside the tool folder"):
        _installation_continuity.tool_python(tool.prefix)


def test_prefix_replacement_after_atomic_write_is_reported_uncertain(tool, monkeypatch):
    original_replace = os.replace

    def replaced(*args, **kwargs):
        original_replace(*args, **kwargs)
        tool.prefix.rename(tool.prefix.with_name("orphan"))
        tool.prefix.mkdir()

    monkeypatch.setattr(os, "replace", replaced)
    with pytest.raises(HeinzelError, match="could not be confirmed"):
        _record(tool)
    assert not tool.startup_state_matches()


@pytest.mark.parametrize("prior", [False, True])
def test_unconfirmed_record_is_invalidated(tool, monkeypatch, prior):
    if prior:
        _record(tool)
        (tool.prefix / "bin/hz").write_text("updated")

    def fail(*_args):
        msg = "uncertain"
        raise HeinzelError(msg)

    monkeypatch.setattr(_installation_continuity, "_confirm_record", fail)
    with pytest.raises(HeinzelError, match="uncertain"):
        _record(tool)
    assert not (tool.prefix / ".heinzel-startup-state").exists()
    assert not tool.startup_state_matches()
    assert (tool.prefix / ".heinzel-startup-pending").exists()


@pytest.mark.real_disk_syncs
def test_interruption_after_record_write_leaves_durable_pending_evidence(tool, monkeypatch):
    def interrupt(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(_installation_continuity, "_confirm_record", interrupt)
    with pytest.raises(KeyboardInterrupt):
        _record(tool)
    assert (tool.prefix / ".heinzel-startup-state").exists()
    assert (tool.prefix / ".heinzel-startup-pending").exists()
    assert not tool.startup_state_matches()
    monkeypatch.undo()
    stale = tool.startup_fingerprint()
    (tool.prefix / "bin/hz").write_text("another generation")
    with pytest.raises(HeinzelError, match="verified generation"):  # the marker never yields to an unverified one
        tool.record_startup_state(expected=stale)
    assert (tool.prefix / ".heinzel-startup-pending").exists()
    _record(tool)  # a later verified generation supersedes the unfinished transaction under the writer lock
    assert not (tool.prefix / ".heinzel-startup-pending").exists()
    assert tool.startup_state_matches()


def test_pending_removal_denial_leaves_guard(tool, monkeypatch):
    original = os.unlink

    def deny(path, *args, **kwargs):
        if path == ".heinzel-startup-pending":
            raise PermissionError
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", deny)
    with pytest.raises(PermissionError):
        _record(tool)
    assert (tool.prefix / ".heinzel-startup-pending").exists()
    assert not tool.startup_state_matches()


def test_foreign_pending_replacement_is_never_removed(tool, monkeypatch):
    confirm = _installation_continuity._confirm_record
    marker = tool.prefix / ".heinzel-startup-pending"

    def replace_marker(*args):
        confirm(*args)
        other = tool.prefix / "foreign-pending"
        other.write_text("other writer")
        other.replace(marker)

    monkeypatch.setattr(_installation_continuity, "_confirm_record", replace_marker)
    with pytest.raises(HeinzelError, match="pending marker changed"):
        _record(tool)
    assert marker.read_text() == "other writer"
    assert not tool.startup_state_matches()


def test_unconfirmed_record_does_not_remove_an_already_replaced_record(tool, monkeypatch):
    record = tool.prefix / ".heinzel-startup-state"

    def replace_then_fail(*_args):
        replacement = tool.prefix / "new-record"
        replacement.write_text("other writer")
        Path(replacement).replace(record)
        msg = "uncertain"
        raise HeinzelError(msg)

    monkeypatch.setattr(_installation_continuity, "_confirm_record", replace_then_fail)
    with pytest.raises(HeinzelError, match="uncertain"):
        _record(tool)
    assert record.read_text() == "other writer"
    assert not tool.startup_state_matches()


def test_observation_reads_fixture_content_twice_and_rechecks_authority(tool, monkeypatch):
    files = tool.prefix / "lib/site-packages/example"
    for index in range(128):
        (files / f"part-{index}.py").write_bytes(b"x" * 1024)
    expected = sum(path.stat().st_size for path in tool.prefix.rglob("*") if path.is_file())
    original_read = os.read
    read_sizes = []

    def counted(fd, size):
        data = original_read(fd, size)
        read_sizes.append(len(data))
        return data

    monkeypatch.setattr(os, "read", counted)
    tool.startup_fingerprint()
    receipt_size = (tool.prefix / "uv-receipt.toml").stat().st_size
    assert sum(read_sizes) == 2 * expected + 5 * receipt_size


def test_replaced_prefix_does_not_inherit_prior_record(tool):
    _record(tool)
    old = tool.prefix.with_name("old")
    tool.prefix.rename(old)
    tool.prefix.mkdir()
    (tool.prefix / ".heinzel-startup-state").write_bytes((old / ".heinzel-startup-state").read_bytes())
    assert not tool.startup_state_matches()


def test_unstable_observation_cannot_be_recorded(tool, monkeypatch):
    _record(tool)
    expected = tool.startup_fingerprint()
    record = tool.prefix / ".heinzel-startup-state"
    prior = record.read_bytes()
    original = _installation_continuity._snapshot
    calls = []

    def changing(prefix: Path) -> str:
        calls.append(1)
        result = original(prefix)
        if len(calls) == 1:
            (prefix / "bin/hz").write_text("changed")
        return result

    monkeypatch.setattr(_installation_continuity, "_snapshot", changing)
    with pytest.raises(HeinzelError, match="verified generation"):
        tool.record_startup_state(expected=expected)
    assert record.read_bytes() == prior
    assert not tool.startup_state_matches()


def test_inspection_diagnostic_identifies_directory_change_without_path(tool, monkeypatch):
    package = tool.prefix / "lib/site-packages/example"
    cache = package / "__pycache__"
    cache.mkdir()
    (cache / "old.pyc").write_bytes(b"inert")
    original = os.scandir
    changes: list[None] = []

    class ChangingScan:
        def __init__(self, fd):
            self.inner = original(fd)

        def __enter__(self):
            return self

        def __iter__(self):
            yield from self.inner
            changes.append(None)
            (package / f"new_{len(changes)}.py").write_bytes(b"inert")  # read content, not bytecode

        def __exit__(self, *_args):
            self.inner.close()

    def scan(fd):
        if isinstance(fd, int) and os.fstat(fd).st_ino == package.stat().st_ino and len(changes) < 100:
            return ChangingScan(fd)
        return original(fd)

    monkeypatch.setattr(os, "scandir", scan)
    with pytest.raises(HeinzelError, match=r"inspection \(directory metadata\)") as error:
        tool.startup_fingerprint()
    assert str(tool.prefix) not in str(error.value)
    assert "example" not in str(error.value)


def test_inspection_diagnostic_distinguishes_snapshot_and_authority(tool, monkeypatch):
    snapshots = iter(("first", "second", "third"))
    monkeypatch.setattr(_installation_continuity, "_snapshot", lambda *_args, **_kwargs: next(snapshots))
    with pytest.raises(HeinzelError, match=r"inspection \(snapshot mismatch\)"):
        _installation_continuity.fingerprint(tool.prefix, lambda: "target")
    monkeypatch.setattr(_installation_continuity, "_snapshot", lambda *_args, **_kwargs: "stable")
    targets = iter(("first", "second"))
    with pytest.raises(HeinzelError, match=r"inspection \(authority mismatch\)"):
        _installation_continuity.fingerprint(tool.prefix, lambda: next(targets))


def test_retry_observes_stable_later_state_without_adopting_it(tool, monkeypatch):
    _record(tool)
    old = tool.startup_fingerprint()
    record = (tool.prefix / ".heinzel-startup-state").read_bytes()
    original = _installation_continuity._snapshot
    calls = []

    def change_once(prefix, **kwargs):
        result = original(prefix, **kwargs)
        calls.append(result)
        if len(calls) == 1:
            (prefix / "bin/hz").write_text("new executable bytes")
        return result

    monkeypatch.setattr(_installation_continuity, "_snapshot", change_once)
    current = tool.startup_fingerprint()
    assert len(calls) == 3
    assert calls[0] != calls[1] == calls[2] == current
    assert current != old
    assert not tool.startup_state_matches()
    with pytest.raises(HeinzelError, match="verified generation"):
        tool.record_startup_state(expected=old)
    assert (tool.prefix / ".heinzel-startup-state").read_bytes() == record


def test_retry_recovers_after_real_atomic_bytecode_temporary_file(tool, monkeypatch):
    import importlib._bootstrap_external as bootstrap
    import threading

    cache = tool.prefix / "lib/site-packages/example/__pycache__"
    cache.mkdir()
    target = cache / "fixture.pyc"
    started = threading.Event()
    release = threading.Event()
    original_replace = bootstrap._os.replace
    original_snapshot = _installation_continuity._snapshot
    calls = []

    def blocked_replace(source, destination):
        assert Path(source).name.startswith("fixture.pyc.")
        started.set()
        assert release.wait(scaled(10))
        return original_replace(source, destination)

    def snapshot(prefix, **kwargs):
        result = original_snapshot(prefix, **kwargs)
        calls.append(result)
        if len(calls) == 1:
            release.set()
            worker.join(timeout=scaled(10))
            assert not worker.is_alive()
        return result

    monkeypatch.setattr(bootstrap._os, "replace", blocked_replace)
    monkeypatch.setattr(_installation_continuity, "_snapshot", snapshot)
    worker = threading.Thread(target=bootstrap._write_atomic, args=(str(target), b"inert"))
    worker.start()
    try:
        assert started.wait(scaled(10))
        result = tool.startup_fingerprint()
        assert len(calls) == 2  # the file Python was still writing is no change either
        assert calls[0] == calls[1] == result
    finally:
        release.set()
        worker.join(timeout=scaled(10))
        assert not worker.is_alive()


def test_retry_keeps_strict_inode_identity_for_rollback(tool, monkeypatch):
    before = tool.rollback_identity()
    original = _installation_continuity._snapshot
    calls = []

    def replace_once(prefix, **kwargs):
        result = original(prefix, **kwargs)
        calls.append(result)
        if len(calls) == 1:
            binary = prefix / "bin/hz"
            replacement = prefix / "bin/new"
            replacement.write_bytes(binary.read_bytes())
            replacement.replace(binary)
        return result

    monkeypatch.setattr(_installation_continuity, "_snapshot", replace_once)
    after = tool.rollback_identity()
    assert len(calls) == 3
    assert calls[0] != calls[1] == calls[2] == after
    assert after != before


@pytest.mark.parametrize("changed_call", range(1, 7))
def test_retry_refuses_authority_change_at_any_observation_boundary(tool, monkeypatch, changed_call):
    calls = []
    snapshots = []

    def authority():
        calls.append(1)
        return "changed" if len(calls) == changed_call + 1 else "initial"

    def snapshot(*_args, **_kwargs):
        snapshots.append(1)
        return str(len(snapshots))

    monkeypatch.setattr(_installation_continuity, "_snapshot", snapshot)
    with pytest.raises(HeinzelError, match="authority mismatch"):
        _installation_continuity.fingerprint(tool.prefix, authority)
    assert len(calls) == changed_call + 1
    assert len(snapshots) <= 3


def test_retry_does_not_retry_inspection_errors(tool, monkeypatch):
    calls = []

    def fail(*_args, **_kwargs):
        calls.append(1)
        msg = "unsafe ownership"
        raise HeinzelError(msg)

    monkeypatch.setattr(_installation_continuity, "_snapshot", fail)
    with pytest.raises(HeinzelError, match="unsafe ownership"):
        _installation_continuity.fingerprint(tool.prefix, lambda: "fixed")
    assert len(calls) == 1


def test_retry_preserves_projected_receipt_and_strict_flags(tool, monkeypatch):
    calls = []

    def snapshot(_prefix, **kwargs):
        calls.append(kwargs)
        return "first" if len(calls) == 1 else "later"

    monkeypatch.setattr(_installation_continuity, "_snapshot", snapshot)
    assert (
        _installation_continuity.fingerprint(tool.prefix, lambda: "fixed", strict_identity=True, receipt=b"projected")
        == "later"
    )
    assert calls == [{"strict_identity": True, "receipt": b"projected"}] * 3


def test_inspection_diagnostic_distinguishes_file_read_and_metadata(tmp_path, monkeypatch):
    import hashlib

    path = tmp_path / "private-name"
    path.write_bytes(b"fixture")
    fd = os.open(path, os.O_RDONLY)
    original = os.read
    try:
        monkeypatch.setattr(os, "read", lambda target, size: b"" if target == fd else original(target, size))
        with pytest.raises(HeinzelError, match=r"inspection \(file short read\)") as error:
            _installation_continuity._regular(fd, hashlib.sha256(), [0, 0])
        assert "private-name" not in str(error.value)
        os.lseek(fd, 0, os.SEEK_SET)

        def changed(target, size):
            chunk = original(target, size)
            if target == fd:
                path.write_bytes(b"changed")
            return chunk

        monkeypatch.setattr(os, "read", changed)
        with pytest.raises(HeinzelError, match=r"inspection \(file metadata\)"):
            _installation_continuity._regular(fd, hashlib.sha256(), [0, 0])
    finally:
        os.close(fd)


def _reads(monkeypatch) -> list[int]:
    sizes: list[int] = []
    original = os.read

    def counted(fd, size):
        data = original(fd, size)
        sizes.append(len(data))
        return data

    monkeypatch.setattr(os, "read", counted)
    return sizes


def test_a_repeated_fingerprint_reuses_settled_content_but_still_walks(tool, monkeypatch):
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)
    first = tool.startup_fingerprint()
    assert tool.startup_fingerprint() == first
    reads = _reads(monkeypatch)
    assert tool.startup_fingerprint() == first
    assert set(reads) <= {0, (tool.prefix / "uv-receipt.toml").stat().st_size}  # the receipt, read for authority
    (tool.prefix / "lib/site-packages/example/__init__.py").chmod(0o666)
    with pytest.raises(HeinzelError, match="unsafe ownership"):
        tool.startup_fingerprint()


def test_a_same_size_rewrite_that_restores_the_mtime_is_read_again(tool, monkeypatch):
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)
    first = tool.startup_fingerprint()
    assert tool.startup_fingerprint() == first
    assert tool.startup_fingerprint() == first
    target = tool.prefix / "lib/site-packages/example/__init__.py"
    before = target.stat()
    time.sleep(scaled(0.05))  # past the filesystem's timestamp granularity; ctime can't be set back
    target.write_text("INITIAL PACKAGE")
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert tool.startup_fingerprint() != first


def test_a_file_too_new_to_tell_a_change_by_is_not_reused(tool, monkeypatch):
    tool.startup_fingerprint()
    tool.startup_fingerprint()
    reads = _reads(monkeypatch)
    tool.startup_fingerprint()
    assert reads


def test_reuse_expires(tool, monkeypatch):
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)
    tool.startup_fingerprint()
    tool.startup_fingerprint()
    monkeypatch.setattr(_installation_continuity, "_REUSE_NS", -1)
    reads = _reads(monkeypatch)
    tool.startup_fingerprint()
    assert reads


def _scan_writing(monkeypatch, directory, write):
    """Make each read of `directory`'s entries write something into it right after listing them."""
    original = os.scandir

    class Scan:
        def __init__(self, fd):
            self.inner = original(fd)

        def __enter__(self):
            return self

        def __iter__(self):
            yield from self.inner
            write()

        def __exit__(self, *_args):
            self.inner.close()

    def scan(fd):
        if isinstance(fd, int) and os.fstat(fd).st_ino == directory.stat().st_ino:
            return Scan(fd)
        return original(fd)

    monkeypatch.setattr(os, "scandir", scan)


def test_bytecode_written_while_a_directory_is_read_is_benign(tool, monkeypatch):
    """The Mini, 0.9.27: a concurrent hz compiling bytecode aborted the update ("directory metadata")."""
    cache = tool.prefix / "lib/site-packages/example/__pycache__"
    cache.mkdir()
    undisturbed = tool.startup_fingerprint()
    written: list[int] = []

    def compile_bytecode():
        written.append(1)
        (cache / f"module_{len(written)}.cpython-314.pyc").write_bytes(b"inert")

    _scan_writing(monkeypatch, cache, compile_bytecode)
    assert tool.startup_fingerprint() == undisturbed
    assert written


def _python_writes(package, number):
    """What the import of one module does for the first time: a cache folder, a file of its own name, then its place."""
    cache = package / "__pycache__"
    cache.mkdir(exist_ok=True)
    writing = cache / f"module_{number}.cpython-315.pyc.{4571828 + number}"
    writing.write_bytes(b"inert")
    if number % 2:
        writing.replace(cache / f"module_{number}.cpython-315.pyc")


@pytest.mark.parametrize("read", ["startup_fingerprint", "rollback_identity", "content_fingerprint"])
def test_a_process_that_imports_all_the_time_never_keeps_two_reads_apart(tool, monkeypatch, read):
    """The Pro, 23 Dec 00:25, load 33: for minutes no two reads agreed, and the update ended half way.

    A new `__pycache__`, the times of its folder and the file Python is writing are each no change, in any reading.
    """
    package = tool.prefix / "lib/site-packages/example"
    undisturbed = getattr(tool, read)()
    written: list[int] = []

    def importing():
        written.append(1)
        _python_writes(package if len(written) < 9 else package.parent, len(written))

    snapshot, reads = _installation_continuity._snapshot, []
    monkeypatch.setattr(
        _installation_continuity, "_snapshot", lambda *args, **kwargs: reads.append(1) or snapshot(*args, **kwargs)
    )
    _scan_writing(monkeypatch, package, importing)
    assert getattr(tool, read)() == undisturbed
    assert len(written) >= len(reads) == 2  # both reads were disturbed, and agreed at once


def test_a_cache_folder_that_goes_between_two_steps_of_a_read_is_no_change(tool, monkeypatch):
    cache = tool.prefix / "lib/site-packages/example/__pycache__"
    cache.mkdir()
    undisturbed = tool.startup_fingerprint()
    original = os.open

    def gone_first(path, *args, **kwargs):
        if path == "__pycache__" and cache.exists():
            cache.rmdir()
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", gone_first)
    assert tool.startup_fingerprint() == undisturbed
    assert not cache.exists()


def test_a_file_python_was_writing_that_is_gone_when_it_is_read_is_no_change(tool, monkeypatch):
    cache = tool.prefix / "lib/site-packages/example/__pycache__"
    cache.mkdir()
    undisturbed = tool.startup_fingerprint()
    writing = cache / "module.cpython-315.pyc.4571828"
    writing.write_bytes(b"inert")
    original = os.stat

    def moved_first(path, *args, **kwargs):
        if path == writing.name and writing.exists():
            writing.replace(cache / "module.cpython-315.pyc")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", moved_first)
    assert tool.startup_fingerprint() == undisturbed


@pytest.mark.parametrize(
    "change",
    [
        lambda package: (package / "module.py.4571828").write_text("x = 1"),
        lambda package: (package / "module.cpython-315.pyc.4571828").write_bytes(
            b"beside its source, not in the cache"
        ),
        lambda package: (
            (package / "__pycache__").mkdir(),
            (package / "__pycache__" / "module.py").write_text("x = 1"),
        ),
        lambda package: ((package / "__pycache__").mkdir(), (package / "__pycache__" / "run.sh").write_text("x")),
        lambda package: (package / "__pycache__").symlink_to(package),
        lambda package: (package / "__init__.py").write_text("other package"),
        lambda package: (package / "new.py").touch(),
        lambda package: package.chmod(0o500),
    ],
    ids=[
        "another-name-beside",
        "beside-its-source",
        "source-in-the-cache",
        "script-in-the-cache",
        "cache-is-a-link",
        "source-changed",
        "source-added",
        "mode-changed",
    ],
)
def test_everything_else_still_counts(tool, change):
    package = tool.prefix / "lib/site-packages/example"
    before = tool.startup_fingerprint(), tool.rollback_identity()
    change(package)
    try:
        after = tool.startup_fingerprint(), tool.rollback_identity()
    except HeinzelError:
        return  # refused outright
    assert after[0] != before[0]
    assert after[1] != before[1]


def test_continuity_files_written_while_the_top_is_read_are_benign(tool, monkeypatch):
    undisturbed = tool.startup_fingerprint()
    _scan_writing(monkeypatch, tool.prefix, lambda: (tool.prefix / ".heinzel-startup-pending").touch(mode=0o600))
    assert tool.startup_fingerprint() == undisturbed


def test_a_file_added_once_while_read_is_retried_and_the_settled_state_observed(tool, monkeypatch):
    package = tool.prefix / "lib/site-packages/example"
    added: list[int] = []

    def add_once():
        if not added:
            added.append(1)
            (package / "late.py").write_text("arrived during the read")

    _scan_writing(monkeypatch, package, add_once)
    observed = tool.startup_fingerprint()
    monkeypatch.undo()
    assert observed == tool.startup_fingerprint()  # the state after the change, read twice alike, never the torn one


def test_a_mode_change_while_read_is_never_benign(tool, monkeypatch):
    package = tool.prefix / "lib/site-packages/example"
    _scan_writing(monkeypatch, package, lambda: package.chmod(0o700 if package.stat().st_mode & 0o055 else 0o755))
    with pytest.raises(HeinzelError, match=r"inspection \(directory metadata\)"):
        tool.startup_fingerprint()


def test_a_stale_marker_goes_only_while_the_tool_matches_its_record(tool):
    """A put-back restored the verified generation, but the failed change's marker held updates and web restarts."""
    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.touch(mode=0o600)
    assert not tool.startup_state_matches()
    (tool.prefix / "bin/hz").write_text("half installed")
    assert not tool.clear_stale_startup_pending()  # uncertain: it stays
    assert marker.exists()
    assert not tool.repaired_startup_state_matches()
    (tool.prefix / "bin/hz").write_text("entrypoint")  # put back as it was
    assert tool.repaired_startup_state_matches()
    assert not marker.exists()
    assert not tool.clear_stale_startup_pending()  # nothing left to remove


def test_an_unsafe_stale_marker_is_never_removed(tool):
    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.symlink_to(tool.prefix / "bin/hz")
    with pytest.raises(HeinzelError, match="pending marker is unsafe"):
        tool.clear_stale_startup_pending()
    assert marker.is_symlink()
    assert not tool.repaired_startup_state_matches()


def test_a_running_writer_keeps_its_marker(tool):
    import fcntl

    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.touch(mode=0o600)
    held = os.open(tool.prefix, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert not tool.clear_stale_startup_pending()
        assert marker.exists()
    finally:
        os.close(held)


def _recreate(prefix: Path) -> None:
    """What uv does for another interpreter: the same files, in a new folder; the continuity files are gone."""
    aside = prefix.with_name("aside")
    prefix.rename(aside)
    prefix.mkdir()
    for entry in aside.iterdir():
        if entry.name not in {".heinzel-startup-state", ".heinzel-startup-pending"}:
            entry.rename(prefix / entry.name)


def test_a_recreated_folder_with_the_same_files_matches_only_by_content(tool):
    generation, content = tool.startup_fingerprint(), tool.content_fingerprint()
    _recreate(tool.prefix)
    assert tool.startup_fingerprint() != generation  # the folder is another one
    assert tool.content_fingerprint() == content  # its files are the same
    (tool.prefix / "bin/hz").write_text("changed")
    assert tool.content_fingerprint() != content


def _reads(monkeypatch):
    """Count the files a walk reads in full."""
    reads = []
    regular = _installation_continuity._regular

    def counted(fd, digest, budget):
        reads.append(fd)
        regular(fd, digest, budget)

    monkeypatch.setattr(_installation_continuity, "_regular", counted)
    return reads


def test_both_fingerprints_are_each_ones_own_value_from_one_pair_of_reads(tool, monkeypatch):
    authority = tool._continuity_authority
    reads = _reads(monkeypatch)
    _installation_continuity._snapshot(tool.prefix)
    walk = len(reads)
    assert walk >= 3
    reads.clear()
    both = tool.startup_and_content_fingerprints()
    assert len(reads) == 2 * walk  # one pair of reads, where each function alone needs one
    assert both == (tool.startup_fingerprint(), tool.content_fingerprint())
    assert both == (
        _installation_continuity._stable(tool.prefix, authority, authority()),
        _installation_continuity._stable(tool.prefix, authority, authority(), folder_identity=False),
    )
    _recreate(tool.prefix)
    generation, content = tool.startup_and_content_fingerprints()
    assert generation != both[0]  # the folder is another one
    assert content == both[1]  # its files are the same
    assert (generation, content) == (tool.startup_fingerprint(), tool.content_fingerprint())


@pytest.mark.parametrize("change", ["bytes", "mode", "added file", "removed file", "link"])
def test_a_tampered_file_changes_both_fingerprints_read_together(tool, change):
    before = tool.startup_and_content_fingerprints()
    package = tool.prefix / "lib/site-packages/example/__init__.py"
    if change == "bytes":
        package.write_text("changed package")
    elif change == "mode":
        package.chmod(0o700)
    elif change == "added file":
        package.with_name("extra.py").write_text("")
    elif change == "removed file":
        package.unlink()
    else:
        package.unlink()
        package.symlink_to("../../../bin/hz")
    after = tool.startup_and_content_fingerprints()
    assert after[0] != before[0]
    assert after[1] != before[1]
    assert after == (tool.startup_fingerprint(), tool.content_fingerprint())
    with pytest.raises(HeinzelError, match="verified generation"):
        tool.record_startup_state(expected=before[0])


def test_both_fingerprints_keep_each_ones_refusals(tool, tmp_path, monkeypatch):
    alias = tmp_path / "alias"
    alias.symlink_to(tool.prefix)
    with pytest.raises(HeinzelError, match="physical path"):
        _installation_continuity.fingerprints(alias, lambda: None)
    with pytest.raises(HeinzelError, match="inspect"):
        _installation_continuity.fingerprints(tmp_path / "missing", lambda: None)
    tool.prefix.chmod(0o775)
    with pytest.raises(HeinzelError, match="not privately owned"):
        tool.startup_and_content_fingerprints()
    tool.prefix.chmod(0o755)
    (tool.prefix / "bin/hz").chmod(0o666)
    with pytest.raises(HeinzelError, match="unsafe ownership"):
        tool.startup_and_content_fingerprints()
    (tool.prefix / "bin/hz").chmod(0o644)
    authorities = iter(["first", "second"])
    with pytest.raises(HeinzelError, match="authority mismatch"):
        _installation_continuity.fingerprints(tool.prefix, lambda: next(authorities))


def test_both_fingerprints_need_two_agreeing_reads_of_both(tool, monkeypatch):
    original = tool.startup_and_content_fingerprints()
    hz = tool.prefix / "bin/hz"
    walk = _installation_continuity._snapshot_both
    reads = []

    def changed_after_first(prefix):
        reads.append(result := walk(prefix))
        if len(reads) == 1:
            hz.write_text("changed between the reads")
        return result

    monkeypatch.setattr(_installation_continuity, "_snapshot_both", changed_after_first)
    both = tool.startup_and_content_fingerprints()
    assert len(reads) == 3  # the first read disagrees with the next two
    assert both != original
    assert both[0] != original[0]
    assert both[1] != original[1]
    monkeypatch.setattr(_installation_continuity, "_snapshot_both", walk)
    assert both == (tool.startup_fingerprint(), tool.content_fingerprint())

    def always_changing(prefix):
        hz.write_text(f"changed {len(reads)}")
        reads.append(None)
        return walk(prefix)

    monkeypatch.setattr(_installation_continuity, "_snapshot_both", always_changing)
    with pytest.raises(HeinzelError, match="snapshot mismatch"):
        tool.startup_and_content_fingerprints()


def test_the_continuity_files_survive_an_install_that_recreates_the_folder(tool):
    _record(tool)
    record = (tool.prefix / ".heinzel-startup-state").read_bytes()
    (tool.prefix / ".heinzel-startup-pending").write_bytes(b"")
    (tool.prefix / ".heinzel-startup-pending").chmod(0o600)
    kept = _installation_continuity.kept_records(tool.prefix)
    assert set(kept) == {".heinzel-startup-state", ".heinzel-startup-pending"}
    _recreate(tool.prefix)
    _installation_continuity.put_back_records(tool.prefix, kept)
    assert (tool.prefix / ".heinzel-startup-state").read_bytes() == record
    assert (tool.prefix / ".heinzel-startup-pending").stat().st_mode & 0o777 == 0o600
    (tool.prefix / ".heinzel-startup-state").write_bytes(b"newer")
    _installation_continuity.put_back_records(tool.prefix, kept)  # an existing one is never replaced
    assert (tool.prefix / ".heinzel-startup-state").read_bytes() == b"newer"
    _installation_continuity.put_back_records(tool.prefix, {})


def test_only_private_continuity_files_are_kept(tool, tmp_path):
    _record(tool)
    (tool.prefix / ".heinzel-startup-state").chmod(0o644)
    assert _installation_continuity.kept_records(tool.prefix) == {}
    assert _installation_continuity.kept_records(tmp_path / "missing") == {}
    (tool.prefix / ".heinzel-startup-state").unlink()
    (tool.prefix / ".heinzel-startup-state").symlink_to(tmp_path)
    assert _installation_continuity.kept_records(tool.prefix) == {}


def test_content_fingerprint_refuses_an_alias(tool, tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tool.prefix)
    with pytest.raises(HeinzelError, match="physical path"):
        _installation_continuity.content_fingerprint(alias, lambda: None)
    with pytest.raises(HeinzelError, match="inspect"):
        _installation_continuity.content_fingerprint(tmp_path / "missing", lambda: None)


def _replace(tool, *, fresh: bool) -> str:
    receipt = tool.prefix / "uv-receipt.toml"
    changed = receipt.read_bytes() + b"# replaced\n"
    return _installation_continuity.replace_receipt(
        tool.prefix, tool._continuity_authority, tool.startup_fingerprint(), lambda: changed, fresh=fresh
    )


def test_the_installer_replaces_the_receipt_over_a_killed_writers_marker(tool):
    """A writer killed after its marker leaves it in the tool folder; the installer's verified tool supersedes it."""
    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.touch(mode=0o600)

    generation = _replace(tool, fresh=True)

    assert not marker.exists()
    assert generation == tool.startup_fingerprint()
    assert not tool.startup_state_matches()  # still unverified until the installer records the new generation
    tool.record_startup_state(expected=generation)
    assert tool.startup_state_matches()


def test_any_other_receipt_change_keeps_a_leftover_marker(tool):
    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.touch(mode=0o600)
    before = (tool.prefix / "uv-receipt.toml").read_bytes()
    with pytest.raises(FileExistsError):
        _replace(tool, fresh=False)
    assert marker.exists()
    assert (tool.prefix / "uv-receipt.toml").read_bytes() == before


def test_the_installer_never_removes_an_unsafe_marker(tool):
    _record(tool)
    marker = tool.prefix / ".heinzel-startup-pending"
    marker.symlink_to(tool.prefix / "bin/hz")
    before = (tool.prefix / "uv-receipt.toml").read_bytes()
    with pytest.raises(HeinzelError, match="pending marker is unsafe"):
        _replace(tool, fresh=True)
    assert marker.is_symlink()
    assert (tool.prefix / "uv-receipt.toml").read_bytes() == before


def test_a_walk_builds_no_path_per_entry_and_reads_nested_continuity_names(tool, monkeypatch):
    """Each continuity check walks the whole tool; per-entry `Path` work made recovery after an update slow."""
    package = tool.prefix / "lib/site-packages/example"
    for index in range(40):
        folder = package / f"module_{index}"
        folder.mkdir()
        for name in ("__init__.py", "a.py", "b.py", "c.py", "d.py"):
            (folder / name).write_text(f"{index} {name}")
    nested = package / ".heinzel-startup-state"
    nested.write_text("a nested file is no continuity record")
    before = _installation_continuity._snapshot(tool.prefix)
    built = []
    initialize = Path.__init__

    def counting(self, *args):
        built.append(1)
        initialize(self, *args)

    monkeypatch.setattr(Path, "__init__", counting)
    for snapshot in (_installation_continuity._snapshot, _installation_continuity._metadata):
        built.clear()
        assert snapshot(tool.prefix)
        assert len(built) < 10, f"{snapshot.__name__} built {len(built)} paths for about 200 entries"
    monkeypatch.undo()
    nested.write_text("changed nested content")
    changed = _installation_continuity._snapshot(tool.prefix)
    assert changed != before
    (tool.prefix / ".heinzel-startup-pending").write_text("top-level continuity files are never read")
    assert _installation_continuity._snapshot(tool.prefix) == changed


def _recorded_on_another_disk(tool, disk):
    """The record the same files had before a restart, when macOS gave their disk the number `disk`."""
    observation = _installation_continuity.Observation(tool.prefix)
    observation.hash.update(f"{disk}:{tool.prefix.stat().st_ino}\0".encode("ascii"))
    root = os.open(tool.prefix, os.O_RDONLY)
    try:
        observation.visit(root, "")
    finally:
        os.close(root)
    return observation.hash.hexdigest()


def _restarted(tool, stored, *, expected=None, platform="darwin", mode=0o600):
    record = tool.prefix / ".heinzel-startup-state"
    record.write_text(stored + "\n")
    record.chmod(mode)
    return _continuity_restart.restarted(
        tool.prefix, tool._continuity_authority, expected=expected or tool.startup_fingerprint(), platform=platform
    )


@pytest.fixture
def disk(tool):
    """A number macOS could have given the disk before: never the one it has now."""
    return next(number for number in (0x1000011, 0x1000012) if number != tool.prefix.stat().st_dev)


def test_a_restart_that_only_renumbered_the_disk_is_told_from_every_change(tool, disk):
    stored = _recorded_on_another_disk(tool, disk)
    assert stored != tool.startup_fingerprint()
    assert _restarted(tool, stored)
    assert not _restarted(tool, stored, platform="linux")  # only macOS's numbers are known
    assert not _restarted(tool, stored, expected="a" * 64)  # not the generation the caller will record
    assert not _restarted(tool, tool.startup_fingerprint())  # the disk kept its number: nothing to explain
    assert not _restarted(tool, _recorded_on_another_disk(tool, 0x2000001))  # no disk of this Mac


@pytest.mark.parametrize("mode", [0o644, 0o666, 0o620])
def test_a_record_others_can_open_speaks_for_no_tool(tool, disk, mode):
    assert not _restarted(tool, _recorded_on_another_disk(tool, disk), mode=mode)


def test_a_record_with_a_second_name_or_behind_a_link_speaks_for_no_tool(tool, disk, tmp_path):
    assert _restarted(tool, _recorded_on_another_disk(tool, disk))
    record, expected = tool.prefix / ".heinzel-startup-state", tool.startup_fingerprint()

    def said():
        return _continuity_restart.restarted(
            tool.prefix, tool._continuity_authority, expected=expected, platform="darwin"
        )

    os.link(record, tmp_path / "second-name")
    assert not said()
    record.unlink()
    record.symlink_to(tmp_path / "second-name")
    with pytest.raises(HeinzelError, match="safely"):
        said()


def test_a_tool_that_changes_between_the_two_readings_is_not_the_same(tool, disk, monkeypatch):
    stored, read = _recorded_on_another_disk(tool, disk), _continuity_restart._on_every_disk

    def then_changed(prefix):
        found = read(prefix)
        (tool.prefix / "lib/site-packages/example/__init__.py").write_text("changed meanwhile")
        return found

    monkeypatch.setattr(_continuity_restart, "_on_every_disk", then_changed)
    assert not _restarted(tool, stored)


@pytest.mark.parametrize("change", ["bytes", "mode", "added", "removed", "folder"])
def test_a_change_beside_the_restart_is_still_a_change(tool, disk, change):
    stored = _recorded_on_another_disk(tool, disk)
    module = tool.prefix / "lib/site-packages/example/__init__.py"
    if change == "bytes":
        module.write_text("another package")
    elif change == "mode":
        module.chmod(0o700)
    elif change == "added":
        (module.parent / "more.py").write_text("")
    elif change == "removed":
        module.unlink()
    else:  # the same files in a new folder
        aside = tool.prefix.with_name("aside")
        tool.prefix.rename(aside)
        shutil.copytree(aside, tool.prefix, symlinks=True)
    assert not _restarted(tool, stored)


def test_a_tool_that_cannot_be_inspected_is_never_said_to_be_the_same(tool, disk):
    stored, expected = _recorded_on_another_disk(tool, disk), tool.startup_fingerprint()
    tool.prefix.chmod(0o777)
    with pytest.raises(HeinzelError, match="privately owned"):
        _restarted(tool, stored, expected=expected)


def _record_killed(tool, step):
    """`record` in a child that ends itself, as a kill would, right before its `step`th step on disk; whether it did."""
    expected, left = tool.startup_fingerprint(), [step]
    with warnings.catch_warnings():  # the child only runs `record` and ends itself
        warnings.filterwarnings("ignore", message=".*multi-threaded.*fork", category=DeprecationWarning)
        child = os.fork()
    if child:
        return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 9

    def kill_before(call, counts=lambda args: True):
        def run(*args, **kwargs):
            left[0] -= counts(args)
            if not left[0]:
                os._exit(9)
            return call(*args, **kwargs)

        return run

    status = 1
    try:
        os.open = kill_before(os.open, lambda args: bool(args[1] & os.O_CREAT))  # only a new file changes the disk
        for name in ("write", "fsync", "replace", "unlink"):
            setattr(os, name, kill_before(getattr(os, name)))
        tool.record_startup_state(expected=expected)
        status = 0
    finally:  # the child never returns into pytest, whatever happened
        os._exit(status)


def _recorded_before_a_restart(tool, renumbered):
    """Record `tool`; with `renumbered`, as it was recorded while its disk still had another number."""
    _record(tool)
    if renumbered:
        others = _continuity_restart._on_every_disk(tool.prefix)[1]
        (tool.prefix / ".heinzel-startup-state").write_text(f"{min(others)}\n")


@pytest.mark.real_disk_syncs
@pytest.mark.parametrize(
    "renumbered", [False, pytest.param(True, marks=pytest.mark.skipif(sys.platform != "darwin", reason="macOS"))]
)
def test_a_record_killed_at_any_step_is_healed_by_the_next_start(tool, renumbered):
    steps = 0
    for step in range(1, 30):
        _recorded_before_a_restart(tool, renumbered)
        if not _record_killed(tool, step):
            break
        steps = step
        tool.clear_stale_startup_pending()
        assert not (tool.prefix / ".heinzel-startup-pending").exists(), step
        assert not list(tool.prefix.glob(".heinzel-continuity-*")), step
        expected = tool.startup_fingerprint()
        assert tool.startup_state_matches() or tool.startup_state_restarted(expected=expected), step
    assert steps >= 8  # marker, its two syncs, the new record, its write and sync, the swap, the marker's removal
    assert tool.startup_state_matches()  # the run that no kill reached


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS numbers its disks anew")
def test_a_tool_changed_since_a_killed_record_keeps_its_marker(tool):
    _recorded_before_a_restart(tool, renumbered=True)
    pending = tool.prefix / ".heinzel-startup-pending"
    pending.touch(mode=0o600)
    (tool.prefix / "bin/hz").write_text("changed")
    assert not tool.clear_stale_startup_pending()
    assert pending.exists()


@pytest.mark.parametrize("left", ["linked", "readable", "longer"])
def test_only_what_a_killed_record_can_have_left_is_removed(tool, tmp_path, left):
    _record(tool)
    (tool.prefix / ".heinzel-startup-pending").touch(mode=0o600)
    other = tool.prefix / f".heinzel-continuity-{'0' * 32}"
    other.write_text("x" * (66 if left == "longer" else 4))
    other.chmod(0o644 if left == "readable" else 0o600)
    if left == "linked":
        os.link(other, tmp_path / "second-name")
    assert not tool.clear_stale_startup_pending()
    assert other.exists()
