"""Where a Heinzel lives, and what it heard of its surroundings, for its person alone (ADR 0229)."""

import time

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _senses
from heinzel.modules.heinzel._beside import keep_beside
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_thing_operations_test import (  # noqa: F401 - fixtures
    kernel,
    session,
    switched_on,
    through,
    user,
)

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on")]
LINE = '[Sat 2026-12-26 14:20] What you sense: {"net": "away"}'


def test_its_home_leaves_empty_what_hz_does_not_know(through, kernel, user, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(_senses, "computer_name", lambda: "larch")
    home = through("home")
    assert (home.computer, home.kind, home.town) == ("larch", "", None)
    assert home.since is not None
    with user.local("cli"):
        whose = _senses._whose(kernel.resolve(SessionCrud))
    # The town of the weather may be the person's; it lives where its Mac is (ADR 0251).
    sheet = _senses.Sheet(at=time.monotonic(), mac="Mac mini", outside={"town": "Lisbon", "weather": "rain"})
    monkeypatch.setitem(_senses._kept, whose, sheet)
    assert (through("home").kind, through("home").town) == ("Mac mini", None)
    monkeypatch.setattr(_senses, "workspace_town", lambda: "Birchwood")
    assert (through("home").kind, through("home").town) == ("Mac mini", "Birchwood")


def test_its_person_reads_word_for_word_what_it_heard(through, kernel, user, session) -> None:  # noqa: F811
    assert through("heard").heard == []
    with user.local("cli"):
        for message in ("message-1", "message-2"):
            keep_beside(kernel.resolve(SessionCrud), session, message, [LINE, message])
    assert [each.lines for each in through("heard").heard] == [[LINE, "message-2"], [LINE, "message-1"]]
    assert len(through("heard", limit=1).heard) == 1


def test_it_shows_also_what_it_senses_now_and_since_when_that_holds(through, kernel, user, monkeypatch) -> None:  # noqa: F811
    unknown = through("heard")
    assert unknown.as_of is None
    assert "outside" not in unknown.now  # not known, so not there
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        whose, now = _senses._whose(crud), crud.clock()
    sheet = _senses.Sheet(at=time.monotonic() - 60, outside={"weather": "rain"}, here=2)
    monkeypatch.setitem(_senses._kept, whose, sheet)
    seen = through("heard")
    assert (seen.now["outside"], seen.now["heinzels"]) == ({"weather": "rain"}, {"others_here": 1})
    assert 55 < (now - seen.as_of).total_seconds() < 65


def test_it_shows_what_its_next_answer_runs_on_and_its_mac(through, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "claude-code")
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda _self, *_a, **_k: None)
    monkeypatch.setattr(UserChatService, "last_named", lambda _self: {"sonnet": "claude-sonnet-5-6"})
    now = through("heard").now
    assert now["runs_on"] == {
        "model": "Sonnet 5.6",
        "version": "claude-sonnet-5-6 when it last answered",
        "effort": "medium",
        "through": "Claude Code, your person's plan",
    }
    assert {"system", "memory", "disk", "running"} <= now["your_mac"].keys()


@pytest.mark.parametrize("name", ["home", "heard"])
def test_no_agent_reads_either(through, name: str) -> None:  # noqa: F811
    with pytest.raises(HeinzelError):
        through(name, way="mcp", caller="agent")
