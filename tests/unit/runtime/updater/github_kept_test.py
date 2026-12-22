"""What the minute check asks GitHub about plugins stays far below the limit without a login."""

import io
from email.message import Message
from urllib.error import HTTPError

import pytest
from pydantic import SecretStr

from heinzel.modules.system.updater import _github_kept

pytestmark = pytest.mark.unit
API = "https://api.github.com/repos/o/r"
SHA = "a" * 40


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def asked(monkeypatch):
    urls = []

    def get(url, token, timeout):
        urls.append(url)
        if "missing" in url:
            raise HTTPError(url, 404, "Not Found", Message(), io.BytesIO())
        return {"url": url}

    monkeypatch.setattr(_github_kept, "get_json", get)
    return urls


@pytest.mark.parametrize("plugins", [1, 4, 25])
def test_an_idle_day_asks_at_most_the_budget_per_hour_after_the_first_look(asked, plugins):
    clock = Clock()
    read = _github_kept.KeptAnswers(clock)
    paths = [f"{API}/git/matching-refs/tags/p{n}/v" for n in range(plugins)]
    paths += [f"{API}/releases/tags/p{n}/v1" for n in range(plugins)]
    paths += [f"{API}/commits/{n:040x}" for n in range(plugins)]
    first = len(paths)
    # The check runs every minute: so for the first hour, and then in steps of ten that only leave out repeats.
    for minute in (*range(60), *range(60, 24 * 60, 10)):
        clock.now = minute * 60.0
        for path in paths:
            assert read(path, None, 1.0) == {"url": path}
        if minute == 0:
            assert len(asked) == first
    assert len(asked) - first <= 24 * _github_kept.PER_HOUR
    assert len(asked) > first  # a new release is still seen


def test_a_commit_is_asked_once_and_a_missing_thing_is_remembered_too(asked):
    clock = Clock()
    read = _github_kept.KeptAnswers(clock)
    for hour in range(5):
        clock.now = hour * 3600.0
        read(f"{API}/contents/pyproject.toml?ref={SHA}", None, 1.0)
        for _ in range(2):
            with pytest.raises(HTTPError) as caught:
                read(f"{API}/releases/tags/missing", None, 1.0)
            caught.value.close()
    assert asked.count(f"{API}/contents/pyproject.toml?ref={SHA}") == 1
    assert asked.count(f"{API}/releases/tags/missing") == 5


def test_a_persons_check_asks_again_what_can_change(asked):
    read = _github_kept.KeptAnswers(Clock())
    for _ in range(2):
        for path in ("/releases/tags/p/v1", f"/commits/{SHA}"):
            read(API + path, None, 1.0)
        _github_kept.ask_again()
    assert (asked.count(f"{API}/releases/tags/p/v1"), asked.count(f"{API}/commits/{SHA}")) == (2, 1)


def test_with_a_login_every_answer_is_fresh(asked):
    read = _github_kept.KeptAnswers()
    for _ in range(3):
        read(API, SecretStr("t"), 1.0)
    assert len(asked) == 3


def test_an_unreachable_github_is_asked_again(monkeypatch):
    answers = iter([OSError("away"), {"ok": True}])

    def get(*_args):
        answer = next(answers)
        if isinstance(answer, OSError):
            raise answer
        return answer

    monkeypatch.setattr(_github_kept, "get_json", get)
    read = _github_kept.KeptAnswers()
    with pytest.raises(OSError, match="away"):
        read(API, None, 1.0)
    assert read(API, None, 1.0) == {"ok": True}
