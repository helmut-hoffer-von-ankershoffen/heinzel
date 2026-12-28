"""A run's record names each thing it was handed, so that the Heinzel can find it again later (ADR 0194)."""

from datetime import UTC, datetime

import pytest
from pydantic import PrivateAttr

from heinzel.modules.heinzel._job_looked import MOST, Looked
from heinzel.modules.heinzel._job_models import JobRun
from heinzel.modules.heinzel._job_records import ENDED
from heinzel.spec._looked_at import Thing, known_as, things_in
from heinzel.spec._model import BaseModel
from tests.unit.modules.heinzel_job_helga_test import READS, SAID, brief, helga, world  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOON = datetime(2026, 12, 26, 12, tzinfo=UTC)


class Line(BaseModel):
    subject: str
    received_at: datetime
    _id_there: str = PrivateAttr(default="")


class Answer(BaseModel):
    lines: list[Line]


def test_a_brief_keeps_what_it_was_handed_and_none_of_its_text(helga):  # noqa: F811
    run = brief(helga)
    assert (run.outcome, run.report, run.looked_at_more) == ("done", SAID, 0)
    named = {(each.kind, each.place, each.subject): each for each in run.looked_at}
    assert ("calendar", "Family", "Ada sings") in named
    [mail] = [each for each in run.looked_at if each.subject == "Reminder"]
    assert (mail.kind, bool(mail.id), mail.at is not None) == ("mail", True, True)
    assert all(each.id for each in run.looked_at)
    kinds = [each.kind for each in run.looked_at]
    assert kinds == sorted(kinds, key=["calendar", "mail"].index)  # in the order it asked
    events = helga.crud.repository.control_read(helga.session).events
    [ended] = [each for each in events if each.kind == ENDED]
    assert "Reminder" not in str(ended.data)  # the subjects stand only with the private report
    assert "book is due" not in run.model_dump_json()  # and a mail's text is not kept a second time


def test_what_was_read_twice_is_named_once(helga):  # noqa: F811
    once = brief(helga).looked_at
    helga.steps = [READS[0], *READS]
    assert brief(helga).looked_at == once


def test_a_run_that_fails_keeps_what_it_had_read(helga):  # noqa: F811
    first = helga.model

    def breaks(messages, info):
        if "Ada sings" in str(messages[-1]):
            raise RuntimeError
        return first(messages, info)

    helga.model = breaks
    run = brief(helga)
    assert run.outcome == "failed"
    assert {each.kind for each in run.looked_at} == {"calendar"}


def test_a_run_that_reads_nothing_names_nothing_and_an_older_one_does_not_say(helga):  # noqa: F811
    helga.steps = []
    assert brief(helga).looked_at == []
    old = {"run_id": "r", "job_id": "brief", "started_at": NOON, "outcome": "done"}
    assert JobRun.model_validate(old).looked_at is None


def test_an_answer_that_was_cut_counts_what_nobody_heard_of():
    lines = [Line(subject=f"Mail “{number}”", received_at=NOON) for number in range(3)]
    for number, line in enumerate(lines):
        known_as(line, f"m{number}")
    looked = Looked()
    looked.note(
        "mail", things_in(Answer(lines=lines), '{"subject": "Mail “0”"}, {"subject": "Mail \\u201c1\\u201d"}, {"su')
    )
    kept = looked.kept()
    assert ([each.id for each in kept["looked_at"]], kept["looked_at_more"]) == (["m0", "m1"], 1)
    looked.note("mail", things_in(Answer(lines=lines)))  # asked again, and all of it was heard
    assert (len(looked.kept()["looked_at"]), looked.kept()["looked_at_more"]) == (3, 0)


def test_only_so_many_are_kept():
    looked = Looked()
    looked.note("mail", [(Thing(str(number), "", "One", NOON), True) for number in range(MOST + 7)])
    assert (len(looked.kept()["looked_at"]), looked.kept()["looked_at_more"]) == (MOST, 7)


def test_a_subject_is_short_plain_and_without_an_address():
    line = Line(subject="Ask ada@example.com\n" + "now " * 100, received_at=NOON)
    [(thing, _)] = things_in(Answer(lines=[line]))
    assert "ada@example.com" not in thing.subject
    assert "\n" not in thing.subject
    assert len(thing.subject) <= 200


class Place(BaseModel):
    name: str


class PluginLine(BaseModel):
    id: list[int]
    title: str
    source: Place
    updated_at: datetime


def test_a_plugins_line_with_fields_of_another_form_is_named_by_what_it_says():
    """One field that was a model broke the whole read."""
    [(thing, heard)] = things_in(PluginLine(id=[1], title="Hedge", source=Place(name="Garden"), updated_at=NOON))
    assert (thing, heard) == (Thing(id="", place="", subject="Hedge", at=NOON), True)


@pytest.mark.parametrize("subject", ["Two  blanks", "A line\nbreak", "Mail of ada@example.com", "Plain"])
def test_a_name_that_is_shown_in_another_way_counts_as_heard(subject):
    answer = Answer(lines=[Line(subject=subject, received_at=NOON), Line(subject="", received_at=NOON)])
    handed = answer.lines[0].model_dump_json()
    assert [heard for _, heard in things_in(answer, handed)] == [True, False]  # one without a name is only counted
