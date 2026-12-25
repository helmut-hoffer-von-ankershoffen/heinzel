"""Only a process that proves it belongs to a session may be ended with it; every other answer is no (ADR 0192, 9)."""

import itertools

import pytest

from heinzel.modules.work._adapter_mark import MARK, may_be_ended, new_mark

pytestmark = pytest.mark.unit

YES, NO, ERROR = 0, 1, -1
OURS = {"mark": YES, "beside": NO}
LOOSE = {"mark": YES, "beside": YES}
ELSEWHERE = {"mark": NO, "beside": NO}
OVER = ELSEWHERE
UNKNOWN = {"mark": ERROR, "beside": ERROR}
ODD = {"mark": NO, "beside": YES}
QUESTIONS = 4


def decided(*states: dict[str, int]) -> bool:
    """The decision about a process that is in one of these states at each question, and then stays in the last."""
    mark, now = new_mark(), itertools.chain(states, itertools.repeat(states[-1]))
    return may_be_ended(mark, lambda name: next(now)["mark" if name == mark else "beside"])


def test_a_process_of_the_session_is_known():
    assert decided(OURS)


@pytest.mark.parametrize("questions", range(QUESTIONS + 1))
@pytest.mark.parametrize("then", [LOOSE, ELSEWHERE, UNKNOWN, ODD], ids=["loose", "elsewhere", "error", "odd"])
def test_a_stranger_is_never_one_whenever_it_enters_its_sandbox_or_ends(questions, then):
    assert not decided(*[LOOSE] * questions, then)


@pytest.mark.parametrize("questions", range(1, QUESTIONS))
@pytest.mark.parametrize("then", [OVER, UNKNOWN, ODD], ids=["over", "error", "odd"])
def test_a_number_that_goes_to_another_process_in_between_proves_nothing(questions, then):
    """The questions are about one life. Once that is over the system forbids all, whoever has its number then."""
    assert not decided(*[OURS] * questions, then)


def test_of_all_answers_only_one_row_is_a_proof():
    def proves(row: tuple[int, ...]) -> bool:
        answers = iter(row)
        return may_be_ended(MARK, lambda _: next(answers))

    rows = itertools.product((YES, NO, ERROR, 2), repeat=QUESTIONS)
    assert [row for row in rows if proves(row)] == [(NO, YES, NO, YES)]


def test_the_name_beside_the_mark_is_a_new_one_of_the_same_kind():
    """Else a stranger's sandbox could tell the two apart, or a program could be made to."""
    mark, names = new_mark(), []
    for _ in range(2):
        may_be_ended(mark, lambda name: names.append(name) or (YES if name == mark else NO))
    first, again, second = names[0], names[2], names[4]
    assert first == again != second
    for name in (first, second):
        assert name != mark
        assert (name.rpartition(".")[0], len(name)) == (mark.rpartition(".")[0], len(mark))
