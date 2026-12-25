"""A run knows that the background service started it only by the open file the service gave it (ADR 0194)."""

import fcntl
import os
import subprocess
import sys

import pytest

from heinzel.services.core._service_mark import FILE, VARIABLE, ServiceMark, handed_over
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

ASKS = """
import os, sys
from pathlib import Path
from heinzel.services.core._service_mark import VARIABLE, handed_over
given = os.environ.get(VARIABLE)
first, second = handed_over(Path(sys.argv[1])), handed_over(Path(sys.argv[1]))
try:
    os.fstat(int(given))
    left = True
except (OSError, TypeError, ValueError):
    left = False
print(first, second, VARIABLE in os.environ, left)
"""


def child(folder, descriptor=None, **environment):
    """What a child that was given `descriptor` finds: the mark, the mark once more, and what is left of it."""
    words = {VARIABLE: str(descriptor)} if descriptor is not None else {}
    done = subprocess.run(
        [sys.executable, "-c", ASKS, str(folder)],
        env={**os.environ, **words, **environment},
        pass_fds=() if descriptor is None else (descriptor,),
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    return done.stdout.split()


@pytest.fixture
def mark(tmp_path):
    mark = ServiceMark(tmp_path, wait=0)
    assert mark.descriptor() is not None
    yield mark
    mark.close()


def test_a_child_of_the_service_has_the_mark_once_and_keeps_nothing_of_it(tmp_path, mark):
    assert child(tmp_path, mark.descriptor()) == ["True", "False", "False", "False"]
    assert child(tmp_path, mark.descriptor()) == ["True", "False", "False", "False"]  # the service still holds it


def test_a_command_typed_by_hand_has_none(tmp_path, mark):
    assert child(tmp_path)[0] == "False"
    assert child(tmp_path, **{VARIABLE: str(mark.descriptor())})[0] == "False"  # the number alone is nothing


def test_the_same_file_opened_by_somebody_else_is_no_mark(tmp_path, mark):
    own = os.open(tmp_path / FILE, os.O_RDWR)
    try:
        assert child(tmp_path, own)[0] == "False"
    finally:
        os.close(own)


def test_nothing_holds_without_a_service_that_runs(tmp_path, mark):
    mark.close()
    own = os.open(tmp_path / FILE, os.O_RDWR)
    try:
        assert child(tmp_path, own)[0] == "False"
    finally:
        os.close(own)


def test_another_locked_file_is_no_mark(tmp_path, mark):
    other = os.open(tmp_path / "other", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(other, fcntl.LOCK_EX)
    try:
        assert child(tmp_path, other)[0] == "False"
    finally:
        os.close(other)


def test_a_file_others_could_open_is_no_mark(tmp_path, mark):
    (tmp_path / FILE).chmod(0o644)
    assert child(tmp_path, mark.descriptor())[0] == "False"


def test_a_link_in_place_of_the_file_gives_no_mark(tmp_path):
    (tmp_path / "elsewhere").touch(mode=0o600)
    (tmp_path / FILE).symlink_to(tmp_path / "elsewhere")
    assert ServiceMark(tmp_path, wait=0).descriptor() is None


@pytest.mark.parametrize("value", ["", "-1", "x", "7e3", "99999999999999999999"])
def test_an_odd_word_is_none(tmp_path, mark, value):
    assert not handed_over(tmp_path, {VARIABLE: value})


def test_a_second_service_gets_the_mark_once_the_first_gave_it_back(tmp_path, mark):
    second = ServiceMark(tmp_path, wait=0)
    assert second.descriptor() is None
    mark.close()
    assert second.descriptor() is not None
    second.close()
