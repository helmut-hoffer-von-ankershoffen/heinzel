"""A run answers a few mails; hz says how many are left and when they come, and the next run begins there (ADR 0197)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import Config, CurrentUser
from heinzel.modules.heinzel import _job_runs
from heinzel.modules.heinzel._job_models import JobRun, JobWhen, MayRead
from heinzel.modules.heinzel._job_times import next_in_words
from heinzel.spec._mail_signs import mail_sign
from tests.unit.modules.heinzel_job_answers_test import ANSWER, MAILS, NEW, SHOW, Post, Writer
from tests.unit.modules.heinzel_job_helga_test import came

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SIGNS = [mail_sign(f"m{number}") for number in range(1, 10)]
HEAD = "Prepared for your press in this chat:\n\n- Your mail: "


@pytest.fixture
def ada(make_kernel, monkeypatch):
    post = Post()
    post.mails = [came(number, f"Guest{number}", f"Table {number}", "Is one free?") for number in range(1, 10)]
    bound = Config(files=(), data={"capabilities": {"mail": "post"}})
    kernel = make_kernel(builtins=True, post=post.module({"read", "write"}), config=bound)
    monkeypatch.setattr(_job_runs, "next_in_words", lambda *_: "at 14:00")
    with kernel.resolve(CurrentUser).local("cli"):
        made = Writer(kernel)
        made.allow(MAILS)
        yield made


def answers(*numbers: int, left: object = ()) -> list[tuple[str, dict]]:
    """A look at the mails and an answer to each of these, which say that those numbered `left` want one, too."""
    still = [SIGNS[each - 1] for each in left] if isinstance(left, tuple) else left
    each = {"text": "Dear guest, yes.", "left": still}
    return [(NEW, {}), *((ANSWER, {"mail": SIGNS[number - 1], **each}) for number in numbers)]


def test_a_run_says_how_many_it_answered_and_when_the_rest_comes(ada):
    run = ada.writes(*answers(1, 2, 3, 4, 5, left=(6, 7, 8, 9)))
    assert run.report == f"{HEAD}5 of 9 answered, the rest at 14:00\n\nNothing needs you."
    assert (run.outcome, run.left) == ("done", SIGNS[5:])
    assert "That was the last one this run may write" in ada.said[-1]


def test_hz_counts_only_mails_the_run_was_shown(ada):
    """The Heinzel has read what strangers wrote; how many are left stands above its report as hz's own word."""
    nobody = [mail_sign(f"nobody-{number}") for number in range(4)]
    run = ada.writes(*answers(1, left=[*nobody, SIGNS[1]]))
    assert (run.left, run.report.startswith(f"{HEAD}1 of 2 answered")) == ([SIGNS[1]], True)


def test_the_next_run_begins_with_what_was_left(ada):
    ada.writes(*answers(1, 2, 3, 4, 5, left=(6, 7, 8, 9)))
    ada.said.clear()
    run = ada.writes(*answers(6, 7, 8, 9, left=()))
    assert f"so begin with them: {', '.join(SIGNS[5:])}." in ada.said[0]
    assert (run.report, run.left) == (f"{HEAD}an answer (4 cards)\n\nNothing needs you.", [])
    ada.said.clear()
    ada.writes()
    assert "still want an answer" not in ada.said[0]


def test_every_run_begins_with_the_same_tools_and_hears_in_its_message_which_mails_have_an_answer(ada):
    ada.writes(*answers(1, 2))
    before = ada.begins, ada.tools_seen
    assert "These mails have an answer" not in ada.said[0]
    ada.said.clear()
    ada.writes()
    assert (
        f"These mails have an answer that waits, was sent or was refused; leave them: {SIGNS[1]}, {SIGNS[0]}."
        in (ada.said[0])
    )
    assert (ada.begins, ada.tools_seen) == before


def test_a_sixth_answer_is_refused_and_counts_as_left(ada):
    run = ada.writes(*answers(1, 2, 3, 4, 5, left=(6,)), *answers(6, left=(7,)))
    assert run.left == SIGNS[5:7]
    assert run.report.startswith(f"{HEAD}5 of 7 answered, the rest at 14:00")


@pytest.mark.parametrize(
    ("left", "stays"),
    [
        ((1, 2, 3), [3]),  # those it answers in this run are none
        ((3, 3), [3]),
        (["not a sign", "Bo", 7, None, SIGNS[3]], [4]),
        ("all of them", []),
        (None, []),
    ],
)
def test_only_mails_without_an_answer_are_left_and_no_word_of_a_stranger_is_kept(ada, left, stays):
    run = ada.writes(*answers(1, 2, left=left))
    assert run.left == [SIGNS[each - 1] for each in stays]
    ada.said.clear()
    ada.writes()
    assert "Bo" not in ada.said[0]


def test_a_mail_that_has_an_answer_from_before_is_not_left(ada):
    ada.writes(*answers(1, left=()))
    assert ada.writes(*answers(2, left=(1, 3))).left == [SIGNS[2]]


def looks(count: int) -> list[tuple[str, dict]]:
    return [(SHOW, {"which": SIGNS[number % 9]}) for number in range(count)]


def test_a_run_that_used_up_its_steps_after_answers_did_its_work_so_far(ada):
    run = ada.writes(*answers(1, 2, left=(3, 4)), *looks(20))
    assert (run.outcome, run.reason, run.left) == ("done", "", SIGNS[2:4])
    assert run.report == f"{HEAD}2 of 4 answered, the rest at 14:00\n\n{ENDED}"
    said = ada.crud.snapshot(ada.session).messages[-1]
    assert (said.text, said.status, said.ending) == (run.report, "completed", None)


ENDED = "The run ended here, for it reached its limit of 12 steps."


def test_one_with_no_mail_left_says_that_only_its_report_is_missing(ada):
    run = ada.writes(*answers(1, left=()), *looks(20))
    assert (run.outcome, run.reason, run.left) == ("partly", ENDED, [])
    assert run.report == f"{HEAD}an answer\n\n{ENDED}"


def test_one_that_wrote_none_has_failed_as_before_and_leaves_what_it_was_told(ada):
    ada.writes(*answers(1, left=(2, 3)))
    run = ada.writes(*looks(20))
    assert (run.outcome, run.left) == ("failed", SIGNS[1:3])
    assert "did not finish its report: it reached its limit of 12 steps" in run.reason


def test_a_run_that_found_none_worth_an_answer_leaves_none(ada):
    ada.writes(*answers(1, left=(2, 3)))
    assert ada.writes((SHOW, {"which": SIGNS[1]})).left == []


def test_one_that_may_not_write_any_more_hears_of_none(ada):
    ada.writes(*answers(1, left=(2,)))
    ada.allow(MayRead(data="mail"))
    ada.said.clear()
    ada.writes()
    assert "still want an answer" not in ada.said[0]


def test_all_five_in_one_step_are_five_answers(ada):
    """A model may call one tool several times in one answer, each time with all the others as left."""
    first = ada.model
    five = [answers(n, left=tuple(m for m in range(1, 10) if m != n))[-1] for n in range(1, 6)]
    steps = [[(NEW, {})], five]

    def model(messages, info):
        if steps:
            ada.said.append("")
            return ModelResponse(parts=[ToolCallPart(*one) for one in steps.pop(0)])
        return first(messages, info)

    ada.model = model
    run = ada.writes()
    assert (len(ada.cards()), run.left) == (5, SIGNS[5:])
    assert run.report.startswith(f"{HEAD}5 of 9 answered, the rest at 14:00")


def test_a_run_kept_by_an_older_hz_left_nothing():
    old = {"run_id": "run-1", "job_id": "enquiries", "started_at": "2026-12-25T13:00:00Z", "outcome": "done"}
    assert JobRun.model_validate(old).left == []


NOON = datetime(2026, 12, 25, 12, 30, tzinfo=UTC)
"""A Friday."""


@pytest.mark.parametrize(
    ("when", "words"),
    [
        (JobWhen(every_minutes=60), f"at {(NOON + timedelta(minutes=30)).astimezone():%H:%M}"),
        (JobWhen(times=["08:00"], days=["sun"]), "on Sunday at 08:00"),
        (JobWhen(), "when it runs again"),
    ],
)
def test_the_next_run_is_named_as_a_person_says_it(when, words):
    assert next_in_words(when, NOON) == words
