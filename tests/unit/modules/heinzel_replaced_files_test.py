"""A question in an hz whose files another process has replaced: it waits for the restart and is never half answered.

On 26 December 2026 a running 0.9.99rc84 beneath which the files of this version were put ended such a turn somewhere in
the middle, and nothing the person wrote later was answered.
"""

import asyncio
import importlib
import sys

import pytest

import heinzel
import heinzel.modules.heinzel as package
from heinzel.modules.heinzel._own_files import require_own_files
from heinzel.services.install import _replaced_files
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_taken_up_test import phone, said, starts, write  # noqa: F401 - the page of a person

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
TURN = "heinzel.modules.heinzel._interactive_turn"
RUN = "heinzel.modules.heinzel._job_report"


@pytest.fixture
def replaced():
    """Another process has put another version in place, and this one had not begun a turn before; until the restart."""
    for name in (TURN, RUN):
        importlib.import_module(name)
    with pytest.MonkeyPatch.context() as older:
        older.setattr(_replaced_files, "_loaded", False)
        older.setattr(_replaced_files, "replaced", lambda: True)
        older.setattr(_replaced_files, "_noticed", type(_replaced_files._noticed)())
        older.delitem(sys.modules, TURN)
        older.delattr(package, "_interactive_turn")
        yield older


def test_a_question_waits_for_the_restart_and_is_answered_by_the_hz_that_starts(phone, replaced):  # noqa: F811
    write(phone, "first", "second")
    with phone.current.local("cli"), pytest.raises(_replaced_files.RestartingError):
        asyncio.run(phone.chat.answer(phone.session, "first"))
    assert _replaced_files.noticed()  # so the server restarts at once, not at its next look for news
    kinds = {event.kind for event in phone.crud.repository.control_read(phone.session).events}
    assert not {kind for kind in kinds if kind.startswith("interactive.")}
    replaced.undo()
    starts(phone)
    assert said(phone) == ["Answer 1", "Answer 2"]


def test_a_run_by_hand_says_the_same_where_the_turn_was_loaded_before(replaced):
    """0.9.99rc84 ended it with “Something in hz broke”."""
    replaced.delitem(sys.modules, RUN)
    replaced.delattr(package, "_job_report")
    with pytest.raises(_replaced_files.RestartingError):
        importlib.import_module(RUN)
    assert _replaced_files.noticed()


@pytest.mark.parametrize(("other", "loaded"), [(False, False), (True, True)])
def test_an_hz_that_needs_nothing_from_the_new_files_goes_on(monkeypatch, other, loaded):
    """Its files are its own, or it loaded all of itself before it replaced them."""
    monkeypatch.setattr(_replaced_files, "_loaded", loaded)
    monkeypatch.setattr(_replaced_files, "replaced", lambda: other)
    require_own_files()


@pytest.mark.parametrize("runs", ["0.9.66", "0.9.98", "0.9.99rc33"])
def test_an_older_hz_that_knows_nothing_of_replaced_files_is_told_by_its_version(monkeypatch, runs):
    """It has no `_replaced_files` in memory: the new one is loaded and takes the new files for its own."""
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    monkeypatch.setattr(_replaced_files, "_words", _replaced_files.UPDATED)  # a server in a test before says others
    monkeypatch.setattr(_replaced_files, "files", lambda: _replaced_files.Files(None, ("heinzel-2.dist-info",)))
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.files())
    require_own_files()  # what is installed is what runs
    monkeypatch.setattr(heinzel, "__version__", runs)
    with pytest.raises(_replaced_files.RestartingError, match="Start it again"):
        require_own_files()
