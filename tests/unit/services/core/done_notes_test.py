"""Notes of what was done: junk stops nothing for good, and a link is never followed."""

import pytest

from heinzel.services.core._done_notes import DoneNotes
from heinzel.services.core._durable_state import StateUnreadableError

pytestmark = pytest.mark.unit


def test_a_line_nested_beyond_measure_names_nothing_and_the_rest_is_settled(tmp_path):
    path = tmp_path / "list.done"
    path.write_text("[" * 100_000 + "\n" + '"A-2"\n', encoding="utf-8")
    found = []
    DoneNotes(path, "The list").settle(found.append)
    assert found == ["A-2"]
    assert path.read_text(encoding="utf-8") == ""


def test_notes_behind_a_link_are_refused_and_what_it_leads_to_stays(tmp_path):
    letter = tmp_path / "letter.txt"
    letter.write_text('"Dear all"\n', encoding="utf-8")
    path = tmp_path / "list.done"
    path.symlink_to(letter)
    found = []
    with pytest.raises(StateUnreadableError, match="nothing was done"):
        DoneNotes(path, "The list").settle(found.append)
    assert found == []
    assert letter.read_text(encoding="utf-8") == '"Dear all"\n'


def test_notes_that_can_be_read_but_not_emptied_say_so_in_a_sentence(tmp_path):
    path = tmp_path / "list.done"
    path.write_text('"A-2"\n', encoding="utf-8")
    path.chmod(0o400)
    found = []
    with pytest.raises(StateUnreadableError, match="The list can't be written now"):
        DoneNotes(path, "The list").settle(found.append)
    assert found == []
