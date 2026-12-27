"""An MCP server ends with its hz, also when that hz was ended for good; nobody else's program is touched (ADR 0197)."""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from heinzel import NothingDue
from heinzel.modules.system.claude import servers_left
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._left import end_left, running_beside
from heinzel.modules.system.claude._switch import SwitchStore, switch_file
from heinzel.services.core import _left_programs
from heinzel.services.core._left_programs import born
from heinzel.testing import scaled
from tests.unit.modules.claude_connections_test import SECRET, configure, entries, server

pytestmark = pytest.mark.unit

ENDED_HZ = {"pid": 2**22 + 1, "born": "long ago"}


@pytest.fixture
def running(tmp_path: Path, monkeypatch) -> Iterator[tuple[FoundConnections, Path, int]]:
    """A server of this hz at work: its client, the folder of the notes and the server's number."""
    monkeypatch.setattr(_left_programs, "GRACE", scaled(1))
    log, store = tmp_path / "calls.jsonl", SwitchStore(tmp_path / "state" / "claude" / "servers.json")
    configure(tmp_path / "home", {"words": server(log)})
    found = FoundConnections(tmp_path / "home", store, environ={"FAKE_TOKEN": SECRET, "PATH": "/usr/bin:/bin"})
    assert found.tools()
    [note] = running_beside(store.path).glob("*.json")
    assert SECRET not in note.read_text()
    assert "words" not in note.read_text()
    assert [entry for entry in entries(log) if "start" in entry]
    yield found, note.parent, int(note.stem)
    found.stop_all()


def rewrite(folder: Path, group: int, **said: object) -> Path:
    note = folder / f"{group}.json"
    note.write_text(json.dumps(json.loads(note.read_text()) | said))
    return note


def test_the_server_of_an_hz_that_was_ended_for_good_is_ended(running):
    _found, folder, group = running
    assert born(group)
    note = rewrite(folder, group, **ENDED_HZ)
    assert end_left(folder) == 1
    assert (born(group), note.exists()) == ("", False)


def test_the_server_of_an_hz_that_still_runs_is_left_alone(running):
    found, folder, group = running
    assert end_left(folder) == 0
    assert born(group)
    found.stop_all()
    assert (born(group), list(folder.iterdir())) == ("", [])


def test_a_program_that_only_got_the_number_is_never_ended(running):
    _found, folder, group = running
    note = rewrite(folder, group, **ENDED_HZ, group_born="another moment")
    assert end_left(folder) == 0
    assert (bool(born(group)), note.exists()) == (True, False)


def test_a_note_nobody_can_read_ends_nothing_and_goes(tmp_path):
    folder = tmp_path / "running"
    folder.mkdir(mode=0o700)
    for name, text in (("1", "{"), ("2", "[]"), ("3", json.dumps({"pid": os.getpid()}))):
        (folder / f"{name}.json").write_text(text)
        (folder / f"{name}.json").chmod(0o600)
    assert end_left(folder) == 0
    assert list(folder.iterdir()) == []


def test_the_service_looks_again_only_while_a_server_is_noted(running, monkeypatch):
    found, folder, _group = running
    monkeypatch.setenv("HZ_CLAUDE_SWITCH_DIR", str(folder.parent.parent))
    assert switch_file().parent == folder.parent
    assert servers_left() == {"ended": 0}
    found.stop_all()
    assert servers_left() == NothingDue(result={"ended": 0}, unless=(folder,))
