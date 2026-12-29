"""Writing in a bundle: what nobody meant to change stays letter for letter (ADR 0218)."""

from datetime import date

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._okf_head import taken_apart
from heinzel.modules.heinzel._okf_write import entry, new_file, new_index, with_entry, with_head, with_log, with_text

pytestmark = pytest.mark.unit

RAW = """---
# who made this
type:   Person   # a remark
title: 'Nele'
x-acme:
  - deep: {a: 1,   b: 0x10}

  - |
    two
    lines
# before the tags
tags: [ alto,choir ]
when: 2026-01-02
---

Text  with two blanks.
"""


def test_one_key_changes_and_every_other_letter_stays():
    now = with_head(RAW, {"title": "Ida: 7", "status": "draft"})
    assert now == RAW.replace("title: 'Nele'", 'title: "Ida: 7"').replace(
        "when: 2026-01-02\n", 'when: 2026-01-02\nstatus: "draft"\n'
    )
    assert with_head(RAW, {"x-acme": None}) == RAW.replace(RAW[RAW.index("x-acme") : RAW.index("# before")], "")
    assert with_head(RAW, {}) == RAW


def test_line_ends_of_windows_stay():
    raw = RAW.replace("\n", "\r\n")
    now = with_text(with_head(raw, {"title": "Ida"}), "One\nTwo\n")
    assert "\n" not in now.replace("\r\n", "")
    assert taken_apart(now).fields["title"] == "Ida"


@pytest.mark.parametrize("head", ["{type: Person, title: Nele}", "a: ["])
def test_a_head_that_can_not_be_changed_line_by_line_is_left_alone(head):
    with pytest.raises(HeinzelError):
        with_head(f"---\n{head}\n---\n", {"title": "Ida"})


@pytest.mark.parametrize("changes", [{"title": "Porch"}, {"title": None}])
def test_a_key_others_repeat_is_not_changed_under_them(changes):
    raw = "---\ntype: Place\ntitle: &t Hall\naliases: [*t]\n---\n\nWords.\n"
    with pytest.raises(HeinzelError, match="hz leaves it as it is"):
        with_head(raw, changes)
    assert "aliases: [*t]" in with_head(raw, {"type": "Room"})
    twice = "---\na: &t Hall\nb: &t Porch\nc: *t\n---\n"
    with pytest.raises(HeinzelError):  # it could still be read, and would say something else
        with_head(twice, {"b": "Roof"})


@pytest.mark.parametrize("said", ["no", "012", "2026-01-02", "a: b", "# x", "“ü” \u2028 \x85", '"', "- x", "~"])
def test_a_text_is_read_back_as_the_text_it_was(said):
    assert taken_apart(new_file({"type": "A", "title": said}, "x")).fields["title"] == said


def test_a_list_gets_an_entry_below_its_heading_and_keeps_what_somebody_wrote():
    raw = new_index("Choir", "Who sings.")
    line = entry("Nele", "people/nele.md", "Sings [alto] <b>")
    raw = with_entry(raw, "", "people/nele.md", line, section="Person")
    assert raw.endswith("# Person\n\n* [Nele](people/nele.md) - Sings \\[alto\\] \\<b\\>\n")
    raw = f"{raw}\n# Places\n\nMy own words.\n"
    raw = with_entry(raw, "", "people/ida.md", "* [Ida](people/ida.md)", section="Person")
    raw = with_entry(raw, "", "hall.md", "* [Hall](hall.md)", section="Place")
    assert raw.endswith("\\>\n* [Ida](people/ida.md)\n\n# Places\n\nMy own words.\n\n* [Hall](hall.md)\n")
    assert with_entry(raw, "", "hall.md", "* [Other](hall.md)", section="Place") == raw  # somebody's own words by now
    now = with_entry(raw, "", "hall.md", "* [Other](hall.md)", before="* [Hall](hall.md)", section="Place")
    assert now == raw.replace("[Hall]", "[Other]")


def test_the_newest_day_of_a_log_stands_first():
    raw = with_log("", date(2026, 5, 1), ["**Creation**: a."])
    raw = with_log(raw, date(2026, 5, 1), ["**Update**: a."])
    raw = with_log(raw, date(2026, 5, 2), ["**Update**: b."])
    assert raw == (
        "# Log\n\n## 2026-05-02\n\n* **Update**: b.\n\n## 2026-05-01\n\n* **Creation**: a.\n* **Update**: a.\n"
    )
