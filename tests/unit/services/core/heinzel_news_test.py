"""Every change is told once, under a number that only grows, to every process and at once in this one."""

import asyncio
import json
import subprocess
import sys
import threading
import time
from contextvars import copy_context

import pytest

from heinzel.services.core import _heinzel_news as news
from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

ONE, TWO = "hz-one", "hz-two"


def test_what_was_told_after_a_number_comes_once_for_each_heinzel(tmp_path):
    assert news.number(tmp_path) == 0
    assert news.since(tmp_path, 0) == ()
    first = news.tell(tmp_path, ONE, "self", "jobs")
    second = news.tell(tmp_path, TWO, "chat")
    third = news.tell(tmp_path, ONE, "self")
    assert first < second < third == news.number(tmp_path)
    assert news.since(tmp_path, third) == ()
    assert news.since(tmp_path, second) == (news.Word(third, ONE, ("self",)),)
    assert news.since(tmp_path, 0) == (news.Word(second, TWO, ("chat",)), news.Word(third, ONE, ("self", "jobs")))
    assert news.tell(tmp_path, ONE) == third  # about nothing: nobody hears of it


def test_a_number_goes_on_growing_when_the_file_is_lost_or_the_clock_goes_back(tmp_path, monkeypatch):
    before = news.tell(tmp_path, ONE, "self")
    assert abs(before - time.time() * 1000) < 60_000  # milliseconds: a page can hold it as a number
    monkeypatch.setattr(news, "_now", lambda: before - 5_000)
    assert news.tell(tmp_path, ONE, "self") == before + 1
    monkeypatch.undo()
    (tmp_path / news.FILE).unlink()
    assert news.number(tmp_path) == 0
    after = news.tell(tmp_path, TWO, "self")
    assert after >= before
    assert news.since(tmp_path, before - 1) is None  # nobody knows what was in the lost file: take everything


@pytest.mark.parametrize("text", ["", "{", "[]", '{"number": 1}', '{"number": "x", "first": 0, "gone": 0, "told": {}}'])
def test_a_damaged_file_is_as_a_lost_one(tmp_path, text):
    (tmp_path / news.FILE).write_text(text)
    assert news.number(tmp_path) == 0
    assert news.tell(tmp_path, ONE, "self") > 0
    assert news.since(tmp_path, 0) != ()


def test_who_was_away_for_longer_than_a_day_takes_everything(tmp_path, monkeypatch):
    old = news.tell(tmp_path, ONE, "self", "jobs")
    monkeypatch.setattr(news, "_now", lambda: old + news.KEPT_MS + 1_000)
    new = news.tell(tmp_path, TWO, "self")
    assert news.since(tmp_path, old - 1) is None
    assert news.since(tmp_path, new + 1) is None  # a number of another file
    assert news.since(tmp_path, old) == (news.Word(new, TWO, ("self",)),)
    assert ONE not in json.loads((tmp_path / news.FILE).read_text())["told"]


def test_only_the_owner_reads_the_file_and_it_names_nobody(tmp_path):
    news.tell(tmp_path, ONE, "self")
    assert (tmp_path / news.FILE).stat().st_mode & 0o777 == 0o600
    assert set(json.loads((tmp_path / news.FILE).read_text())) == {"number", "first", "gone", "told"}
    assert [each.name for each in tmp_path.iterdir() if each.name.startswith(".")] == []


def test_a_change_stands_also_when_nobody_can_be_told(tmp_path, monkeypatch):
    told = news.tell(tmp_path, ONE, "self")

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(news, "_write", full)
    assert news.tell(tmp_path, ONE, "self") == told


def test_a_press_hears_what_it_told_itself_also_from_its_threads_and_nothing_else(tmp_path):
    with news.told_here() as outer:
        news.tell(tmp_path, ONE, "self")
        with news.told_here() as inner:
            thread = threading.Thread(target=copy_context().run, args=(news.tell, tmp_path, TWO, "jobs"))
            thread.start()
            thread.join()
            stranger = threading.Thread(target=news.tell, args=(tmp_path, "hz-three", "self"))
            stranger.start()
            stranger.join()
        news.tell(tmp_path, ONE, "chat")
    news.tell(tmp_path, ONE, "own")
    assert [(word.session, word.parts) for word in inner] == [(TWO, ("jobs",))]
    assert [(word.session, word.parts) for word in outer] == [(ONE, ("self",)), (TWO, ("jobs",)), (ONE, ("chat",))]


def test_many_threads_never_get_the_same_number(tmp_path):
    got = list[int]()
    threads = [
        threading.Thread(target=lambda: got.extend(news.tell(tmp_path, ONE, "self") for _ in range(20)))
        for _ in range(5)
    ]
    for each in threads:
        each.start()
    for each in threads:
        each.join()
    assert len(set(got)) == 100
    assert max(got) == news.number(tmp_path)


def test_an_ear_hears_this_process_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "LOOK_SECONDS", 60.0)  # so it can't have looked by itself

    async def run() -> float:
        with news.Ear(tmp_path) as ear:
            assert not await ear.wait(scaled(0))
            began = time.monotonic()
            threading.Timer(scaled(0.05), news.tell, (tmp_path, ONE, "self")).start()
            assert await ear.wait(scaled(20))
            assert ear.heard == news.number(tmp_path)
            assert not await ear.wait(scaled(0))  # it said so already
            return time.monotonic() - began

    assert asyncio.run(run()) < scaled(5)


def test_an_ear_hears_another_process_within_a_quarter_of_a_second(tmp_path):
    news.tell(tmp_path, ONE, "self")
    code = (
        "import sys, time; from pathlib import Path; from heinzel.services.core import _heinzel_news as news;"
        "sys.stdin.readline(); news.tell(Path(sys.argv[1]), 'hz-two', 'self'); print(time.time(), flush=True)"
    )

    async def run(other: subprocess.Popen[str]) -> float:
        assert other.stdin is not None
        with news.Ear(tmp_path) as ear:
            print(file=other.stdin, flush=True)
            assert await ear.wait(process_hang())
            return time.time()

    with subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as other:
        heard = asyncio.run(run(other))
        assert other.stdout is not None
        told = float(other.stdout.readline())
    assert heard - told < scaled(news.LOOK_SECONDS + 0.5)
    assert news.LOOK_SECONDS <= 0.25
