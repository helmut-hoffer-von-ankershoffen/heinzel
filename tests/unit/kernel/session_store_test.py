"""The storage contract is independent of a module's event vocabulary or model provider."""

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import threading
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionStore
from heinzel.kernel.session import _session as published_records
from heinzel.kernel.session import _session_store as published_store
from heinzel.services.session import _session_io, _session_store
from heinzel.services.session._session_io import MAX_LINE
from heinzel.spec import _session as session_records

pytest_plugins = ("tests.fixtures.flushes",)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 10, 25, 10, tzinfo=UTC)


def store(tmp_path, **kwargs):
    return SessionStore(tmp_path / "sessions", clock=lambda: NOW, **kwargs)


def append(sessions, session="one", kind="turn.started", **kwargs):
    with sessions.writer(session) as writer:
        return writer.append(kind, **kwargs)


def test_session_facades_keep_sdk_types_and_published_module_names():
    assert SessionEvent is published_records.SessionEvent is session_records.SessionEvent
    assert SessionStore is published_store.SessionStore is _session_store.SessionStore
    for name in ("SessionRead", "SessionHead", "SessionEvent"):
        model = getattr(published_records, name)
        assert model is getattr(session_records, name)
        assert model.__module__ == "heinzel.kernel.session._session"
    for name in ("SessionStore", "SessionWriter"):
        storage = getattr(published_store, name)
        assert storage is getattr(_session_store, name)
        assert storage.__module__ == "heinzel.kernel.session._session_store"


def test_session_head_reads_named_columns_and_historic_sqlite_values():
    index = sqlite3.connect(":memory:")
    index.row_factory = sqlite3.Row
    try:
        row = index.execute(
            "SELECT ? AS projection, ? AS problem, ? AS updated, ? AS hash, ? AS seq, ? AS session",
            ('{"legacy": [1, null]}', "old problem", None, None, "7", 42),
        ).fetchone()
        assert row is not None
        head = _session_store.SessionStore._head(row)  # pyright: ignore[reportPrivateUsage]
        assert (head.session, head.seq, head.hash, head.updated) == ("42", 7, None, None)
        assert head.projection == {"legacy": [1, None]}
        assert head.problem == "old problem"
    finally:
        index.close()


def test_session_index_schema_leaves_no_partial_tables_on_failure(tmp_path):
    path = tmp_path / "index.sqlite"

    def deny_event_lines(action, name, *_):
        if action == sqlite3.SQLITE_CREATE_TABLE and name == "event_lines":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    index = sqlite3.connect(path)
    try:
        index.execute("PRAGMA synchronous = FULL")
        index.set_authorizer(deny_event_lines)
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            index.executescript(_session_store.SCHEMA)
    finally:
        index.close()

    index = sqlite3.connect(path)
    try:
        assert index.execute("SELECT name FROM sqlite_master").fetchall() == []
    finally:
        index.close()


def test_published_schema_script_commits_without_its_caller(tmp_path):
    path = tmp_path / "index.sqlite"
    index = sqlite3.connect(path)
    try:
        index.executescript(published_store.SCHEMA)
        assert not index.in_transaction
    finally:
        index.close()
    index = sqlite3.connect(path)
    try:
        assert index.execute("SELECT COUNT(*) FROM event_lines").fetchone() == (0,)
    finally:
        index.close()


def test_projection_revision_changes_only_when_its_rebuild_commits(tmp_path):
    sessions = store(tmp_path, projection_version="old")
    append(sessions, data={"state": "ready"})
    original = sessions.heads()
    path = sessions.root / "index.sqlite"

    def interrupted(_previous, _event):
        msg = "projection interrupted"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="projection interrupted"):
        store(tmp_path, project=interrupted, projection_version="new").heads()
    index = sqlite3.connect(path)
    try:
        assert index.execute("SELECT version FROM meta").fetchall() == [("old",)]
    finally:
        index.close()
    assert store(tmp_path, projection_version="new").heads() == original


def test_interrupted_index_setup_closes_its_connection(tmp_path, monkeypatch):
    opened = []
    connect = sqlite3.connect

    class Interrupted(sqlite3.Connection):
        def executescript(self, script):
            super().executescript(script)
            msg = "index setup interrupted"
            raise RuntimeError(msg)

    def interrupt(*args, **kwargs):
        connection = connect(*args, factory=Interrupted, **kwargs)
        opened.append(connection)
        return connection

    sessions = store(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", interrupt)
        with pytest.raises(RuntimeError, match="index setup interrupted"):
            sessions.heads()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened[0].execute("SELECT 1")
    assert sessions.heads() == []


@pytest.mark.parametrize(("fixture", "level"), [(None, 2), ("no_disk_waits", 0)])
def test_only_a_test_that_asks_for_it_skips_the_disk_sync(tmp_path, monkeypatch, request, fixture, level):
    synced, levels = [], []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda descriptor: synced.append(descriptor) or real(descriptor))
    if fixture:
        request.getfixturevalue(fixture)
    sessions = store(tmp_path)
    sync = sessions._sync

    def observed(root, index, **options):
        levels.append(index.execute("PRAGMA synchronous").fetchone()[0])
        return sync(root, index, **options)

    monkeypatch.setattr(sessions, "_sync", observed)
    append(sessions, data={"state": "ready"})
    assert set(levels) == {level}
    assert bool(synced) is (fixture is None)


def test_the_envelope_chains_exact_bytes_and_fsyncs_before_indexing(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    calls = []
    sync = os.fsync
    insert = SessionStore._insert

    def fsync(descriptor):
        calls.append("sync")
        sync(descriptor)

    def inserted(index, session, event):
        assert calls[-1] == "sync"
        calls.append("index")
        insert(index, session, event)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(SessionStore, "_insert", staticmethod(inserted))
    first = append(sessions, key="wake-1", turn="turn-1", data={"size": 3})
    second = append(sessions, kind="turn.finished", turn="turn-1")
    lines = (sessions.root / "one/session.jsonl").read_bytes().splitlines(keepends=True)
    assert first.seq == 1
    assert first.prev is None
    assert first.ts == NOW
    assert second.seq == 2
    assert second.prev == hashlib.sha256(lines[0]).hexdigest()
    assert sessions.read("one").events == [first, second]
    assert calls.count("index") == 2


def test_a_checkpoint_key_is_idempotent_and_conflicting_data_is_refused(tmp_path):
    sessions = store(tmp_path)
    first = append(sessions, key="request-1", data={"count": 1})
    assert append(sessions, key="request-1", data={"count": 1}) == first
    with pytest.raises(HeinzelError, match="different data"):
        append(sessions, key="request-1", data={"count": 2})
    # One effect has several checkpoints with the same key, distinguished by kind.
    append(sessions, kind="effect.done", key="request-1")
    assert len(sessions.read("one").events) == 2


def test_atomic_checkpoint_replacement_is_bounded_private_and_durable(tmp_path, recorded_flushes):
    # A hundred real flushes ran past the 5 s budget on a loaded runner; each replacement must still flush.
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        for value in range(100):
            flushed = len(recorded_flushes)
            writer.replace_checkpoint("outbox", {"version": 1, "watermark": value})
            assert len(recorded_flushes) > flushed, f"replacement {value} was not flushed"
        assert writer.checkpoint("outbox") == {"version": 1, "watermark": 99}
    path = sessions.root / "one/checkpoint-outbox.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert len(path.read_bytes()) < 128
    assert sessions.read("one").events == []
    assert sessions.writer("one")


def test_checkpoint_rejects_partial_content_and_symlink(tmp_path):
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        writer.replace_checkpoint("outbox", {"version": 1})
    path = sessions.root / "one/checkpoint-outbox.json"
    path.write_bytes(b'{"version":')
    with sessions.writer("one") as writer, pytest.raises(HeinzelError, match="checkpoint"):
        writer.checkpoint("outbox")
    path.unlink()
    target = tmp_path / "outside.json"
    target.write_text('{"version":1}\n')
    path.symlink_to(target)
    with sessions.writer("one") as writer, pytest.raises(OSError, match="symbolic link"):
        writer.checkpoint("outbox")


@pytest.mark.parametrize(
    ("first", "second"), [({"enabled": True}, {"enabled": 1}), ({"nested": [False]}, {"nested": [0]})]
)
def test_idempotency_distinguishes_json_booleans_from_numbers(tmp_path, first, second):
    sessions = store(tmp_path)
    append(sessions, key="request-1", data=first)
    with pytest.raises(HeinzelError, match="different data"):
        append(sessions, key="request-1", data=second)


def test_non_json_data_is_refused_even_when_a_key_already_exists(tmp_path):
    sessions = store(tmp_path)
    append(sessions, key="request-1", data={"values": [1]})
    with pytest.raises(ValidationError):
        append(sessions, key="request-1", data={"values": (1,)})


def test_index_failure_after_durable_append_recovers_without_a_second_event(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    insert = SessionStore._insert

    def fail(*_args):
        msg = "simulated index failure"
        raise sqlite3.OperationalError(msg)

    monkeypatch.setattr(SessionStore, "_insert", staticmethod(fail))
    with pytest.raises(sqlite3.OperationalError, match="simulated"):
        append(sessions, key="request-1")
    monkeypatch.setattr(SessionStore, "_insert", staticmethod(insert))
    event = append(sessions, key="request-1")
    assert event.seq == 1
    assert len(sessions.read("one").events) == 1


def test_unknown_kinds_are_verified_then_skipped_by_the_reader(tmp_path):
    sessions = store(tmp_path)
    first = append(sessions)
    append(sessions, kind="future.added", data={"new_field": True})
    final = append(sessions, kind="turn.finished")
    assert sessions.read("one", kinds={"turn.started", "turn.finished"}).events == [first, final]
    assert sessions.read("one").problem is None


@pytest.mark.parametrize("damage", ["edited", "deleted-last", "cut-last", "oversized", "sequence", "version"])
def test_damage_is_contained_and_never_repaired_by_a_read(tmp_path, damage):
    sessions = store(tmp_path)
    append(sessions)
    append(sessions, kind="turn.finished", data={"size": 1})
    path = sessions.root / "one/session.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    if damage == "cut-last":  # a confirmed line, so this is no interrupted write
        path.write_bytes(b"".join(lines)[:-1])
    elif damage == "oversized":
        path.write_bytes(b"".join(lines) + b"x" * (MAX_LINE + 1))
    elif damage == "deleted-last":
        path.write_bytes(lines[0])
    else:
        data = json.loads(lines[-1])
        if damage == "edited":
            data["data"] = {"size": 2}
        elif damage == "sequence":
            data["seq"] = 9
        else:
            data["v"] = 2
        path.write_bytes(lines[0] + (json.dumps(data) + "\n").encode())
    damaged = path.read_bytes()
    assert sessions.read("one").problem
    assert sessions.reindex()[0].problem
    assert sessions.reindex()[0].problem  # rebuilding twice must not accept a changed tail
    assert path.read_bytes() == damaged
    with pytest.raises(HeinzelError):
        append(sessions, kind="turn.finished")
    assert append(sessions, session="two").seq == 1


@pytest.mark.parametrize("written", [1, 40, -1])
@pytest.mark.parametrize("before", [0, 2])
def test_a_line_that_an_interrupted_write_left_unfinished_locks_nothing(tmp_path, before, written):
    whole = store(tmp_path / "whole")
    kept = [append(whole, kind="turn.finished", data={"size": size}) for size in range(before)]
    append(whole, kind="cut.off", data={"text": "ü" * 40})
    cut = (whole.root / "one/session.jsonl").read_bytes().splitlines(keepends=True)[-1][:written]
    sessions = store(tmp_path)
    for event in kept:
        append(sessions, kind=event.kind, data=event.data)
    append(sessions, session="two")
    path = sessions.root / "one/session.jsonl"
    if not before:
        with sessions.writer("one"):
            path.touch(0o600)
    good = path.read_bytes()
    path.write_bytes(good + cut)

    read = sessions.read("one")
    assert (read.events, read.problem) == (kept, None)
    assert [head.problem for head in sessions.heads()] == [None, None]
    assert path.read_bytes() == good + cut  # reading repairs nothing

    after = append(sessions, kind="turn.finished", data={"size": 9})
    assert sessions.read("one").events == [*kept, after]
    assert sessions.read("one").problem is None
    assert [head.problem for head in sessions.reindex()] == [None, None]
    [aside] = path.parent.glob(".unfinished-*")
    assert aside.read_bytes() == cut
    assert aside.stat().st_mode & 0o777 == 0o600


def test_a_write_that_a_full_disk_cuts_off_can_be_done_again(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    first = append(sessions)

    def full(descriptor):
        os.ftruncate(descriptor, os.fstat(descriptor).st_size - 5)
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(_session_io.os, "fsync", full)
        with pytest.raises(OSError, match="No space left"):
            append(sessions, kind="turn.finished")
    again = append(sessions, kind="turn.finished")
    assert sessions.read("one").events == [first, again]


def test_missing_index_is_rebuilt_and_queries_do_not_open_unchanged_spines(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    append(sessions, data={"state": "waiting"})
    expected = sessions.heads()
    (sessions.root / "index.sqlite").unlink()
    assert sessions.heads() == expected

    def no_scan(_folder):
        pytest.fail("An indexed listing must not open an unchanged spine")

    monkeypatch.setattr(_session_store, "scan", no_scan)
    assert sessions.heads() == expected


def test_a_broken_index_is_quarantined_and_rebuilt(tmp_path):
    sessions = store(tmp_path)
    append(sessions, data={"state": "asleep"})
    expected = sessions.heads()
    (sessions.root / "index.sqlite").write_bytes(b"not a sqlite database")
    assert sessions.heads() == expected
    assert len(list(sessions.root.glob(".index-*.sqlite"))) == 1


def test_a_projection_is_rebuildable_and_skips_unknown_kinds(tmp_path):
    def project(previous, event):
        return {**previous, **event.data} if event.kind == "state.changed" else previous

    sessions = store(tmp_path, project=project, projection_version="state-v1")
    append(sessions, kind="state.changed", data={"state": "waiting", "version": 1})
    append(sessions, kind="future.added", data={"untrusted": "ignored"})
    expected = sessions.heads()
    assert expected[0].projection == {"state": "waiting", "version": 1}
    assert sessions.reindex() == expected
    assert store(tmp_path, project=project, projection_version="state-v2").heads() == expected


def test_reprojection_keeps_the_checkpoint_that_detects_a_changed_tail(tmp_path):
    sessions = store(tmp_path)
    append(sessions, data={"count": 1})
    path = sessions.root / "one/session.jsonl"
    data = json.loads(path.read_text())
    data["data"] = {"count": 2}
    path.write_text(json.dumps(data) + "\n")
    assert store(tmp_path, projection_version="v2").heads()[0].problem


def test_turn_bodies_are_private_opaque_json_and_do_not_enter_the_spine(tmp_path):
    sessions = store(tmp_path)
    conversation = {"messages": [{"role": "user", "content": "A private draft"}]}
    with sessions.writer("one") as writer:
        digest = writer.append_body("turn-1", conversation)
        writer.append_body("turn-1", {"tool": "read", "result": [1, 2]})
        assert writer.body("turn-1") == [conversation, {"tool": "read", "result": [1, 2]}]
        writer.append("step.finished", data={"body_hash": digest}, turn="turn-1")
    assert "A private draft" not in (sessions.root / "one/session.jsonl").read_text()
    for path in sessions.root.rglob("*"):
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)


def test_expired_or_damaged_bodies_do_not_break_the_spine(tmp_path):
    sessions = store(tmp_path)
    append(sessions)
    with sessions.writer("one") as writer:
        writer.append_body("turn-1", {"message": "private"})
        path = sessions.root / "one/turns/turn-1.jsonl"
        for damaged in [b"{}", b"not-json\n"]:
            path.write_bytes(damaged)
            with pytest.raises(HeinzelError, match="turn body"):
                writer.body("turn-1")
            with pytest.raises(HeinzelError, match="turn body"):
                writer.append_body("turn-1", {"new": "checkpoint"})
            assert path.read_bytes() == damaged
        path.unlink()
        with pytest.raises(FileNotFoundError):
            writer.body("turn-1")
    assert sessions.read("one").problem is None


def test_a_saved_hash_detects_valid_json_edits_before_resume(tmp_path):
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        digest = writer.append_body("turn-1", {"message": "original"})
        assert writer.body("turn-1", expected_hash=digest) == [{"message": "original"}]
        (sessions.root / "one/turns/turn-1.jsonl").write_text('{"message":"edited"}\n')
        with pytest.raises(HeinzelError, match="saved checkpoint"):
            writer.body("turn-1", expected_hash=digest)
        with pytest.raises(HeinzelError, match="hex digest"):
            writer.body("turn-1", expected_hash="not-a-hash")


def test_a_committed_body_can_be_read_while_the_session_writer_is_active(tmp_path):
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        digest = writer.append_body("snapshot-1", {"message": "committed"})
        writer.append("step.finished", data={"body_id": "snapshot-1", "body_hash": digest})
        writer.append_body("snapshot-2", {"message": "new work"})
        assert sessions.body("one", "snapshot-1", expected_hash=digest) == [{"message": "committed"}]
    assert sessions.body("one", "snapshot-1", expected_hash=digest) == [{"message": "committed"}]


def test_public_body_read_requires_a_hash_and_rejects_changed_or_missing_content(tmp_path):
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        digest = writer.append_body("snapshot-1", {"message": "original"})
    with pytest.raises(HeinzelError, match="hex digest"):
        sessions.body("one", "snapshot-1", expected_hash="not-a-hash")
    with pytest.raises(TypeError):
        sessions.body("one", "snapshot-1", expected_hash=None)
    path = sessions.root / "one/turns/snapshot-1.jsonl"
    path.write_text('{"message":"edited"}\n')
    with pytest.raises(HeinzelError, match="saved checkpoint"):
        sessions.body("one", "snapshot-1", expected_hash=digest)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        sessions.body("one", "snapshot-1", expected_hash=digest)


def test_public_body_read_cannot_follow_a_symlink_or_escape_its_session(tmp_path):
    sessions = store(tmp_path)
    with sessions.writer("one") as writer:
        digest = writer.append_body("snapshot-1", {"message": "private"})
    outside = tmp_path / "outside"
    outside.write_text('{"message":"outside"}\n')
    outside.chmod(0o600)
    path = sessions.root / "one/turns/snapshot-1.jsonl"
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises(OSError, match="snapshot-1"):
        sessions.body("one", "snapshot-1", expected_hash=digest)
    with pytest.raises(HeinzelError):
        sessions.body("../outside", "snapshot-1", expected_hash=digest)
    with pytest.raises(HeinzelError):
        sessions.body("one", "../outside", expected_hash=digest)
    assert outside.read_text() == '{"message":"outside"}\n'


def test_a_root_symlink_reports_safe_guidance_without_the_private_path(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    path = tmp_path / "linked-root"
    path.symlink_to(private)
    with pytest.raises(HeinzelError, match="cannot be opened safely") as failure:
        SessionStore(path).heads()
    assert str(tmp_path) not in str(failure.value)
    assert failure.value.__suppress_context__


@pytest.mark.parametrize("value", ["../other", "/outside", "a/b", "", ".", "a\x00b"])
def test_paths_cannot_escape_the_store(tmp_path, value):
    sessions = store(tmp_path)
    with pytest.raises(HeinzelError), sessions.writer(value):
        pass
    with sessions.writer("one") as writer, pytest.raises(HeinzelError):
        writer.append_body(value, None)


@pytest.mark.parametrize("target", ["session.jsonl", "lock", "index.sqlite", "index.lock"])
def test_existing_symlinks_are_never_followed(tmp_path, target):
    sessions = store(tmp_path)
    append(sessions)
    outside = tmp_path / "outside"
    outside.write_text("untouched")
    parent = sessions.root / "one" if target in {"session.jsonl", "lock"} else sessions.root
    path = parent / target
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises((HeinzelError, OSError)):
        append(sessions)
    assert outside.read_text() == "untouched"
    if target == "session.jsonl":
        assert append(sessions, session="two").seq == 1


def test_hardlinks_and_public_permissions_are_refused(tmp_path):
    sessions = store(tmp_path)
    append(sessions)
    outside = tmp_path / "outside"
    outside.write_text("private")
    outside.chmod(0o600)
    path = sessions.root / "one/session.jsonl"
    path.unlink()
    path.hardlink_to(outside)
    with pytest.raises(HeinzelError):
        append(sessions)
    path.unlink()
    sessions.root.chmod(0o755)
    with pytest.raises(HeinzelError, match="0700"):
        sessions.heads()


def test_oversized_checkpoints_and_naive_timestamps_are_refused(tmp_path):
    sessions = store(tmp_path)
    with pytest.raises(HeinzelError, match="too large"):
        append(sessions, data={"long": "x" * 65536})
    with pytest.raises(ValidationError, match="offset"):
        SessionEvent(seq=1, ts=NOW.replace(tzinfo=None), prev=None, kind="created")
    with pytest.raises(ValidationError, match="version"):
        SessionEvent.model_validate_json('{"v":true,"seq":1,"ts":"2026-10-25T00:00:00Z","prev":null,"kind":"created"}')


def test_a_writer_cannot_outlive_its_lock_or_open_a_second_writer(tmp_path):
    sessions = store(tmp_path)
    with (
        sessions.writer("one") as writer,
        pytest.raises(HeinzelError, match="another writer") as taken,
        sessions.writer("one"),
    ):
        pass
    assert taken.value.busy  # so whoever may wait knows that a moment later it may be free
    with pytest.raises(HeinzelError, match="writer context"):
        writer.append("created")


def test_a_missing_spine_is_reported_without_losing_its_checkpoint(tmp_path):
    sessions = store(tmp_path)
    event = append(sessions)
    (sessions.root / "one/session.jsonl").unlink()
    head = sessions.heads()[0]
    assert head.seq == event.seq
    assert head.problem == "Session spine is missing"
    with pytest.raises(HeinzelError, match="missing"):
        append(sessions)


@pytest.mark.parametrize("mode", [0o755, 0o000, 0o300])
def test_unsafe_directory_permissions_do_not_block_other_sessions_and_restore_cleanly(tmp_path, mode):
    sessions = store(tmp_path)
    append(sessions)
    folder = sessions.root / "one"
    folder.chmod(mode)
    try:
        assert append(sessions, session="two").seq == 1
        assert sessions.heads()[0].problem
    finally:
        folder.chmod(0o700)
    assert sessions.read("one").problem is None


def test_indexed_listing_validates_open_directories_without_redundant_path_stats(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    append(sessions, session="one", data={"state": "waiting"})
    append(sessions, session="two", data={"state": "asleep"})
    expected = sessions.heads()
    original = os.stat
    spine_stats = []

    def checked(path, *args, **kwargs):
        if kwargs.get("dir_fd") is not None:
            assert path not in {"one", "two"}, "Directory metadata must come from its opened no-follow descriptor"
            if path == "session.jsonl":
                assert kwargs["follow_symlinks"] is False
                spine_stats.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", checked)
    assert sessions.heads() == expected
    assert len(spine_stats) == 2  # every spine still gets a fresh descriptor-relative checkpoint stat


def test_listing_refuses_a_session_replaced_with_a_symlink_after_enumeration(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    append(sessions)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (outside / "session.jsonl").write_text("untouched")
    original = os.open
    attempted = False

    def swapped(path, flags, *args, **kwargs):
        nonlocal attempted
        if path == "one" and kwargs.get("dir_fd") is not None:
            attempted = True
            assert flags & os.O_DIRECTORY
            assert flags & os.O_NOFOLLOW
            (sessions.root / "one").rename(sessions.root / "saved")
            (sessions.root / "one").symlink_to(outside, target_is_directory=True)
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swapped)
    with pytest.raises(OSError, match=r"Too many levels of symbolic links|Not a directory"):
        sessions.heads()
    assert attempted
    assert (outside / "session.jsonl").read_text() == "untouched"


@pytest.mark.parametrize("mode", [0o000, 0o300])
def test_unknown_unreadable_unsafe_directories_do_not_block_existing_sessions(tmp_path, mode):
    sessions = store(tmp_path)
    append(sessions)
    folder = sessions.root / "unknown"
    folder.mkdir(mode=0o700)
    folder.chmod(mode)
    try:
        assert append(sessions, session="two").seq == 1
        heads = sessions.heads()
        assert [head.session for head in heads] == ["one", "two"]
        assert all(head.problem is None for head in heads)
    finally:
        folder.chmod(0o700)


@pytest.mark.parametrize("replacement", ["private-directory", "symlink", "regular-file"])
def test_directory_permission_failure_fallback_does_not_hide_private_or_replaced_entries(
    tmp_path, monkeypatch, replacement
):
    sessions = store(tmp_path)
    append(sessions)
    original = os.open
    path = sessions.root / "one"

    def blocked(name, flags, *args, **kwargs):
        if name == "one" and kwargs.get("dir_fd") is not None:
            assert flags & os.O_DIRECTORY
            assert flags & os.O_NOFOLLOW
            if replacement != "private-directory":
                path.rename(sessions.root / "saved")
                if replacement == "symlink":
                    path.symlink_to(tmp_path / "absent", target_is_directory=True)
                else:
                    path.write_text("not a directory")
                    path.chmod(0o000)
            msg = "fixture directory open failure"
            raise PermissionError(msg)
        return original(name, flags, *args, **kwargs)

    try:
        with monkeypatch.context() as patched:  # back before the test's folder is deleted
            patched.setattr(os, "open", blocked)
            with pytest.raises(PermissionError, match="fixture directory open failure"):
                sessions.heads()
    finally:
        if replacement != "private-directory":
            path.unlink()
            (sessions.root / "saved").rename(path)


@pytest.fixture
def looked_into(monkeypatch):
    """The names of the folders that were opened, in order."""
    names, real = [], os.open

    def opened(path, flags, *args, **kwargs):
        if flags & os.O_DIRECTORY and isinstance(path, str):
            names.append(path)
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", opened)
    return names


@pytest.mark.parametrize("many", [3, 12])
def test_a_question_about_one_session_looks_into_no_other_folder(tmp_path, looked_into, many):
    sessions = store(tmp_path)
    for number in range(many):
        append(sessions, session=f"s-{number}")
    looked_into.clear()

    assert len(sessions.read("s-1").events) == 1
    assert sessions.indexed_page("s-1", position=(0, None), anchor=None, limit=5)[1][0] == 1
    append(sessions, session="s-1", kind="turn.finished")
    assert set(looked_into) == {"s-1"}

    looked_into.clear()
    assert {head.session: head.seq for head in sessions.heads()} == {f"s-{n}": 1 + (n == 1) for n in range(many)}
    assert sorted(looked_into) == sorted(f"s-{number}" for number in range(many))


def test_what_another_hand_changed_shows_at_the_next_read(tmp_path):
    sessions, other = store(tmp_path), store(tmp_path)
    first = append(sessions)
    assert sessions.read("one").events == [first]
    second = append(other, kind="turn.finished")
    assert sessions.read("one").events == [first, second]
    append(other, session="two")
    assert [(head.session, head.seq) for head in sessions.heads()] == [("one", 2), ("two", 1)]

    path = sessions.root / "one/session.jsonl"
    path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
    assert "differs" in sessions.read("one").problem
    assert [bool(head.problem) for head in sessions.heads()] == [True, False]
    path.unlink()
    assert "missing" in sessions.read("one").problem
    shutil.rmtree(path.parent)
    with pytest.raises(FileNotFoundError):
        sessions.read("one")
    assert [head.problem for head in sessions.heads()] == ["Session spine is missing", None]


def test_a_question_about_one_session_leaves_the_damage_of_another_to_be_found(tmp_path):
    sessions = store(tmp_path)
    append(sessions)
    append(sessions, session="two")
    (sessions.root / "two/session.jsonl").write_bytes(b"")
    (sessions.root / "index.sqlite").touch()
    append(sessions, kind="turn.finished")
    assert sessions.read("one").problem is None
    assert "differs" in sessions.read("two").problem


def test_readers_wait_for_no_other_reader(tmp_path):
    sessions = store(tmp_path)
    event = append(sessions)
    done = []

    def ask():
        done.append(sessions.read("one").events)
        done.append([head.seq for head in sessions.heads()])
        done.append(sessions.indexed_page("one", position=(0, None), anchor=None, limit=5)[0].events)

    with (sessions.root / "index.lock").open("rb") as other:
        fcntl.flock(other, fcntl.LOCK_SH)
        asking = threading.Thread(target=ask, daemon=True)
        asking.start()
        asking.join(3)
        assert done == [[event], [1], [event]]


def test_a_reader_shows_no_line_before_it_is_confirmed(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    first = append(sessions)
    scan, meanwhile = _session_store.scan, []

    def late(folder):
        if not meanwhile:
            meanwhile.append(None)
            meanwhile.append(append(sessions, kind="turn.finished"))
        return scan(folder)

    monkeypatch.setattr(_session_store, "scan", late)
    assert sessions.read("one").events == [first]
    assert sessions.read("one").events == [first, meanwhile[1]]


def test_a_spine_cut_off_between_the_look_and_the_read_is_damage(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    append(sessions)
    monkeypatch.setattr(_session_store, "scan", lambda _folder: session_records.SessionRead())
    assert "differs" in sessions.read("one").problem
