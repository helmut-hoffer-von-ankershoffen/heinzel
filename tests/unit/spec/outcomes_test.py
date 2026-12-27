"""Which errors say that a change may have been made all the same (ADR 0197)."""

import subprocess

import pytest

from heinzel import HeinzelError
from heinzel.spec._outcomes import UnknownOutcomeError, nobody_knows

pytestmark = pytest.mark.unit


def caused(by: Exception) -> HeinzelError:
    error = HeinzelError("The server gave no answer")
    error.__cause__ = by
    return error


class ReadTimeout(Exception):  # noqa: N818 - as web clients call theirs, which are no TimeoutError
    pass


@pytest.mark.parametrize(
    ("error", "unknown"),
    [
        (UnknownOutcomeError("?"), True),
        (HeinzelError("It may have happened: look first."), True),
        (HeinzelError("Slack did not answer (TimeoutError); it may or may not have been posted."), True),
        (HeinzelError("Slack did not answer (TimeoutError); it may or may not have happened."), True),
        (TimeoutError("60 s"), True),
        (caused(TimeoutError("60 s")), True),
        (caused(ReadTimeout("60 s")), True),
        (caused(subprocess.TimeoutExpired("gws", 60)), True),
        (caused(ConnectionRefusedError()), False),
        (HeinzelError("Refused (403)."), False),
        (HeinzelError("You may have no more than five."), False),
        (KeyError("id"), False),
    ],
)
def test_an_answer_that_did_not_come_leaves_open_what_happened(error, unknown):
    assert nobody_knows(error) is unknown
