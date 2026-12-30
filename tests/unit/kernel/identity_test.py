"""Trusted installation identity survives independent processes and refuses unsafe storage."""

import os

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError, Principal

pytestmark = pytest.mark.unit


def test_context_is_required_deny_by_default_and_restored_on_failure(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    identity = CallIdentity(Principal("u-" + "1" * 32), "api-bearer", "test", "server")
    assert identity.permissions == frozenset()
    with pytest.raises(HeinzelError, match="authenticated"):
        user.principal()
    with user.using(identity):
        assert user.principal() == identity.principal

        def fails():
            with user.using(None):
                with pytest.raises(HeinzelError, match="authenticated"):
                    user.principal()
                raise RuntimeError

        with pytest.raises(RuntimeError):
            fails()
        assert user.context() is identity
    with pytest.raises(HeinzelError, match="authenticated"):
        user.context()
    with user.local("cli"):
        assert user.context().permissions == frozenset({"private:read", "private:write"})
    with user.local_read("mcp-stdio"):
        assert user.context().authentication == "mcp-stdio"
        assert user.principal() == user.owner()
        assert user.context().permissions == frozenset({"private:read"})
    with pytest.raises(HeinzelError, match="authenticated"):
        user.context()


@pytest.mark.parametrize("target", ["directory", "owner", "lock", "hardlink", "permissions", "malformed"])
def test_unsafe_or_damaged_storage_is_refused_without_private_path(tmp_path, target):
    secret = tmp_path / "private-location"
    directory = secret / "identity"
    user = CurrentUser(directory)
    user.owner()
    owner = directory / "owner-v1"
    if target == "directory":
        moved = secret / "moved"
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
    elif target in {"owner", "lock"}:
        path = owner if target == "owner" else directory / "owner.lock"
        moved = secret / "moved"
        path.rename(moved)
        path.symlink_to(moved)
    elif target == "hardlink":
        os.link(owner, secret / "copy")
    elif target == "permissions":
        owner.chmod(0o644)
    else:
        owner.write_text("invalid\n")
    with pytest.raises(HeinzelError) as caught:
        user.owner()
    assert str(secret) not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.real_disk_syncs
def test_a_crash_before_publish_cannot_leave_a_partial_owner(tmp_path, monkeypatch, flushed_inodes):
    directory = tmp_path / "identity"
    original = os.rename

    def interrupt(source, target, *, src_dir_fd, dst_dir_fd):
        assert target == "owner-v1"
        assert src_dir_fd == dst_dir_fd
        owner = os.stat(source, dir_fd=src_dir_fd)
        assert (owner.st_dev, owner.st_ino) in flushed_inodes
        msg = "simulated failure before publication"
        raise OSError(msg)

    monkeypatch.setattr(os, "rename", interrupt)
    with pytest.raises(HeinzelError):
        CurrentUser(directory).owner()
    assert not (directory / "owner-v1").exists()
    assert not list(directory.glob(".owner-*"))
    monkeypatch.setattr(os, "rename", original)
    first = CurrentUser(directory).owner()
    second = CurrentUser(directory).owner()
    assert (directory / "owner-v1").exists()
    assert second == first


def test_scopes_are_copied_before_a_trusted_caller_can_change_them():
    scopes = {"private:read"}
    identity = CallIdentity(Principal("u-" + "1" * 32), "api-bearer", "test", "server", scopes)
    scopes.add("private:write")
    assert identity.permissions == frozenset({"private:read"})


def test_only_publishing_the_owner_waits_for_the_disk(tmp_path, monkeypatch):
    user = CurrentUser(tmp_path / "identity")
    synced = []
    monkeypatch.setattr(os, "fsync", lambda fd: synced.append(os.fstat(fd).st_ino))
    first = user.owner()
    assert synced == [p.stat().st_ino for p in (tmp_path, user.directory / "owner-v1", user.directory)]
    synced.clear()
    assert CurrentUser(user.directory).owner() == first
    assert synced == []
