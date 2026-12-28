"""What was added to a journal since it was read: only that is gone through, and only behind the very same bytes."""

import json

import pytest

from heinzel.services.session import _session_store, _spine_memory, _spine_tail
from heinzel.services.session._session_store import SessionStore
from heinzel.services.session._spine_tail import BEGIN, TailMemory, further

pytestmark = pytest.mark.unit


@pytest.fixture
def store(tmp_path, monkeypatch, no_disk_waits):
    """A journal of its own, and nothing remembered of any."""
    fresh = TailMemory()
    monkeypatch.setattr(_spine_tail, "TAILS", fresh)
    monkeypatch.setattr(_session_store, "TAILS", fresh)
    monkeypatch.setattr(_spine_memory, "SETTLED", 0)
    return SessionStore(tmp_path / "store")


def add(store, *names: str) -> None:
    with store.writer("talk", wait=True) as writer:
        for name in names:
            writer.append("said", key=name)


def keys(more) -> list[str | None]:
    return [each.key for each in more.events]


def parsed(monkeypatch) -> list[bytes]:
    """The lines that are gone through from now on."""
    real, seen = _spine_tail.follow, list[bytes]()

    def follow(*args):
        for line in real(*args):
            seen.append(line)
            yield line

    monkeypatch.setattr(_spine_tail, "follow", follow)
    return seen


def test_only_what_is_new_is_gone_through(store, monkeypatch):
    add(store, *map(str, range(300)))
    first = further(store, "talk", BEGIN)
    seen = parsed(monkeypatch)
    assert (first.anew, len(first.events)) == (True, 300)
    assert keys(further(store, "talk", first.at)) == []
    add(store, "a", "b")
    more = further(store, "talk", first.at)
    assert (keys(more), more.anew, more.at[0]) == (["a", "b"], False, 302)
    assert not seen


def test_what_another_process_wrote_is_read_from_the_file(store, monkeypatch):
    add(store, "a")
    at = further(store, "talk", BEGIN).at
    with monkeypatch.context() as there:
        there.setattr(_session_store, "TAILS", TailMemory())
        add(store, "b")
    seen = parsed(monkeypatch)
    more = further(store, "talk", at)
    assert (keys(more), more.anew, len(seen)) == (["b"], False, 1)


@pytest.mark.parametrize("meanwhile", ["while it is read", "before the index is asked"])
def test_what_is_written_at_this_very_moment_does_not_cost_the_whole_journal(store, monkeypatch, meanwhile):
    add(store, *map(str, range(300)))
    first = further(store, "talk", BEGIN)
    monkeypatch.setattr(_session_store, "TAILS", TailMemory())  # as another process: what it writes is not told here
    add(store, "a")
    scanned, stamped, once = _spine_tail._scanned, _spine_tail.stamp_of, ["b"]

    def writes(real):
        def then(*args):
            found = real(*args)
            if once:
                add(store, once.pop())
            return found

        return then

    if meanwhile == "while it is read":
        monkeypatch.setattr(_spine_tail, "stamp_of", writes(stamped))
    else:
        monkeypatch.setattr(_spine_tail, "_scanned", writes(scanned))
    seen = parsed(monkeypatch)
    more = further(store, "talk", first.at)
    assert (keys(more), more.anew, len(seen)) == (["a", "b"], False, 3)  # “a” at both looks, and nothing before it


def test_a_journal_that_was_changed_is_never_gone_on_with(store):
    add(store, "a", "b")
    at = further(store, "talk", BEGIN).at
    file = store.root / "talk" / "session.jsonl"
    file.write_text(file.read_text(encoding="utf-8").replace('"a"', '"x"'), encoding="utf-8")
    more = further(store, "talk", at)
    assert more.anew
    assert more.problem


def test_who_stood_somewhere_else_gets_all_of_it(store):
    add(store, "a", "b")
    further(store, "talk", BEGIN)
    more = further(store, "talk", (1, "0" * 64))
    assert (keys(more), more.anew) == (["a", "b"], True)


def test_whoever_was_away_for_long_gets_all_of_it(store, monkeypatch):
    monkeypatch.setattr(_spine_tail, "LAST", 3)
    add(store, "a")
    at = further(store, "talk", BEGIN).at
    add(store, *"bcdef")
    more = further(store, "talk", at)
    assert (keys(more), more.anew, more.at[0]) == ([*"abcdef"], True, 6)


def test_a_line_that_is_not_finished_does_not_count_yet(store):
    add(store, "a")
    at = further(store, "talk", BEGIN).at
    with (store.root / "talk" / "session.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps({"v": 1})[:4])
    assert keys(further(store, "talk", at))[1:] == []


def test_no_journal_is_no_journal(store):
    with pytest.raises(FileNotFoundError):
        further(store, "talk", BEGIN)
