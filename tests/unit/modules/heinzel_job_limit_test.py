"""What a Heinzel's jobs may use in a day: the day's sum, the pause with one notice, and what only a press allows."""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.usage import RequestUsage

from heinzel import CallIdentity, HeinzelError, JobInactive, SessionEvent, UsageEntry
from heinzel.kernel import ProcessOutcome
from heinzel.modules.heinzel import _job_day_tool, _job_limit, _job_operations, _job_runs, _said_language
from heinzel.modules.heinzel._job_left import RunFile
from heinzel.modules.heinzel._job_limit import (
    LIMIT,
    USED,
    USUAL,
    WENT_ON,
    answer_day,
    day_limit,
    go_on,
    limit_of,
    open_day_ask,
    set_limit,
)
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_records import ENDED, open_asks
from heinzel.modules.heinzel._job_runs_on import RunsOn
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._said_changes import NAMELESS
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.testing import scaled
from tests._fake_claude import CONTRACT_OPTIONS
from tests.unit.modules.heinzel_job_runs_test import ALL, House
from tests.unit.modules.user_chat_test import FixtureConfig

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOON = datetime(2026, 3, 4, 12, tzinfo=UTC)


def event(kind, hours=0.0, key=None, **data) -> SessionEvent:
    """One record, so many hours after noon."""
    return SessionEvent(seq=1, prev="0" * 64, ts=NOON + timedelta(hours=hours), kind=kind, key=key, data=data)


def ran(cost, hours=0.0, run=None) -> SessionEvent:
    return event(ENDED, hours, run, job_id="blog", outcome="done", cost_usd=cost)


def used(cost, hours=0.0, run="run") -> SessionEvent:
    return event(USED, hours, job_id="blog", run_id=run, usd=cost)


@pytest.mark.parametrize(
    ("events", "total", "held"),
    [
        ([], 0, False),
        ([used(0.4), used(0.5)], 0.9, False),
        ([used(0.6), used(0.5)], 1.1, True),
        ([used(0.6), used(0.1), ran(0.7, run="run")], 0.7, False),  # the end repeats what the requests said
        ([used(0.6), ran(0.8, run="run")], 0.8, False),  # and has the one whose line was lost
        ([used(0.6, hours=-20), used(0.1), ran(0.7, run="run")], 0.1, False),  # over midnight, each on its day
        ([ran(5, hours=-24), ran(0.5)], 0.5, False),  # yesterday's
        ([used(None), used(0.5)], 0.5, False),  # an AI that names no price
        ([used(1.2), event(WENT_ON), used(0.7)], 1.9, False),  # as much once more
        ([used(1.2), event(WENT_ON), used(0.7), used(0.4)], 2.3, True),
        ([event(WENT_ON, hours=-24), used(1.2)], 1.2, True),  # that was for yesterday
        ([event(LIMIT, hours=-99, usd=3.0), used(1.2)], 1.2, False),
        ([event(LIMIT, usd=None), used(99)], 99, False),
        ([event(LIMIT, usd="2.00"), used(1.2)], 1.2, True),  # nobody can read it: the usual one holds
        ([event(LIMIT, amount=2), used(1.2)], 1.2, True),
        ([used(1.2), event(LIMIT, usd=2.0)], 1.2, False),  # more than before, so they go on
        ([used(0.6), event(LIMIT, usd=0.5)], 0.6, True),
    ],
)
def test_the_day_is_the_sum_of_its_requests(events, total, held):
    day = day_limit(events, NOON)
    assert day.used_usd == pytest.approx(total)
    assert (day.until is not None) is held
    if held:
        midnight = day.until.astimezone()
        assert NOON < midnight <= NOON + timedelta(days=1)
        assert (midnight.hour, midnight.minute) == (0, 0)


def test_what_counts_against_the_limit_begins_anew_with_each_press():
    day = day_limit([used(1.2), event(WENT_ON), used(0.7), event(LIMIT, usd=5.0)], NOON)
    assert (day.used_usd, day.counted_usd) == (1.9, 0.7)  # so the jobs may use 4.30 more today, 6.20 in all


_NOTHING = {
    "input_tokens": 0,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
    "output_tokens": 0,
}
_NO = {
    "type": "assistant",
    "error": "rate_limit",
    "message": {
        "id": "msg-0",
        "model": "<synthetic>",
        "content": [{"type": "text", "text": "API Error: Request rejected (429)"}],
        "usage": _NOTHING,
    },
}
REFUSED = {
    "refused": [
        _NO,
        {"type": "result", "is_error": True, "api_error_status": 429, "total_cost_usd": 0, "usage": _NOTHING},
    ],
    "refused without a word of its use": [_NO],
}
"""What Claude Code 2.1.332 prints when the AI refuses a request, cut to what counts."""


class Claude:
    """Claude Code in this process: every answer says that it was worth sixty cents."""

    def __init__(self) -> None:
        self.asked, self.ends = 0, ""

    def __call__(self, command, *, cancel=None, **_more) -> ProcessOutcome:
        if command[1:] == ["--version"]:
            return ProcessOutcome(0, "2.1.312 (Claude Code)", "")
        if command[1:] == ["--help"]:
            return ProcessOutcome(0, " ".join(CONTRACT_OPTIONS), "")
        if command[1:3] == ["auth", "status"]:
            said = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
            return ProcessOutcome(0, json.dumps(said), "")
        self.asked += 1
        if self.ends in REFUSED:
            return ProcessOutcome(1, "\n".join(json.dumps(row) for row in REFUSED[self.ends]), "")
        if self.ends:  # it had read everything and begun to write
            message = {
                "id": "msg-1",
                "model": "claude-sonnet-5-5",
                "content": [],
                "usage": {"input_tokens": 4, "cache_creation_input_tokens": 150_000, "output_tokens": 9_000},
            }
            printed = json.dumps({"type": "assistant", "message": message}) + '\n{"type": "ass'
            if self.ends == "by hz":
                cancel.wait(scaled(20))
            code = {"by hz": None, "by the system": -9, "too long": 0}[self.ends]
            return ProcessOutcome(code, printed, "", truncated=self.ends == "too long")
        result = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "permission_denials": [],
            "structured_output": {"kind": "tool", "name": "final_result", "arguments": {"report": "All is well."}},
            "usage": {"input_tokens": 2, "cache_read_input_tokens": 9000, "output_tokens": 70},
            "total_cost_usd": 0.6,
        }
        return ProcessOutcome(0, json.dumps(result), "")


class Dear(House):
    """A Heinzel on Claude Code whose jobs cost a lot, with the ledger of what they used."""

    def __init__(self, tmp_path) -> None:
        cli = tmp_path / "claude"
        cli.write_text("#!/bin/sh\n")
        cli.chmod(0o700)
        super().__init__(tmp_path, config=FixtureConfig(cli))
        self.claude = Claude()
        self.entries: list[UsageEntry] = []
        self.chat._execute, self.chat._usage = self.claude, self.entries.append

    @property
    def day(self):
        return limit_of(self.crud, self.session)

    @property
    def events(self):
        return self.crud.repository.control_read(self.session).events


@pytest.fixture
def dear(tmp_path):
    house = Dear(tmp_path)
    with house.user.local("cli"):
        yield house


def test_the_jobs_pause_at_the_limit_and_their_person_hears_it_once(dear):
    dear.job(tell="never")
    assert dear.due()["outcome"] == "done"
    assert dear.notices.sent == []
    assert dear.last().cost_usd == 0.6
    assert dear.due()["outcome"] == "done"  # begun below the limit, it is not cut off
    [(title, body)] = set(dear.notices.sent)
    assert title.endswith("pauses until tomorrow")
    assert "about $1.20 today at list prices" in body
    assert "$1.00 a day" in body
    held = dear.due()
    assert isinstance(held, JobInactive)
    assert "a day" in held.reason
    assert len({each["key"] for each in dear.notices.more}) == 1  # the notification service sends a key once
    assert dear.notices.more[0]["route"] == f"/heinzel/{dear.session}"
    go_on(dear.crud, dear.session)
    assert dear.due()["outcome"] == "done"
    assert dear.due()["outcome"] == "done"
    assert isinstance(dear.due(), JobInactive)
    assert len({each["key"] for each in dear.notices.more}) == 2  # held once more, said once more


def test_a_press_runs_a_held_job_all_the_same(dear):
    dear.job(tell="never")
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    assert isinstance(dear.due(), JobInactive)
    assert dear.runs.now(dear.session, "blog", wait=True).outcome == "done"


@pytest.mark.parametrize("ends", ["by hz", "by the system", "too long"])
def test_a_run_whose_request_never_ended_has_used_something(dear, monkeypatch, ends):
    """A job too heavy for its time is ended each time; without a count it would never reach the limit."""
    pace = TurnPace(
        requests=12, seconds=scaled(3), history_bytes=0, closing_seconds=scaled(1), request_seconds=scaled(0.5)
    )
    monkeypatch.setattr(_job_runs, "PACE", pace)
    dear.claude.ends = ends
    dear.job(tell="never")
    assert dear.due()["outcome"] == "failed"
    assert len(dear.entries) == dear.claude.asked > 0
    assert dear.entries[0].model == "claude-sonnet-5-5"
    assert dear.entries[0].cache_write_tokens == 150_000
    assert dear.day.used_usd == pytest.approx(dear.last().cost_usd, abs=1e-5)
    assert dear.last().cost_usd > 0.3


@pytest.mark.parametrize("ends", ["refused", "refused without a word of its use"])
def test_a_request_that_was_refused_has_used_nothing(dear, ends):
    """The plan is used up or the sign-in has ended: Claude Code says so in a message of its own, with no tokens."""
    dear.claude.ends = ends
    dear.job(tell="never")
    dear.due()
    assert dear.last().outcome == "failed"
    assert dear.entries == []
    assert dear.day.used_usd == 0


@pytest.fixture
def far_from_midnight(dear, monkeypatch):
    """Freeze the ledger and its day together. The six workers still race on the real scheduler."""
    instant = dear.crud.repository.clock()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr(dear.crud.repository, "clock", lambda: instant)
    monkeypatch.setattr(_job_limit, "datetime", Clock)


@pytest.mark.usefixtures("far_from_midnight")
def test_jobs_of_the_same_time_do_not_run_past_the_limit_together(dear):
    """Each was looked at before the first had cost anything; so each is looked at once more when its turn comes."""
    names = [f"job-{number}" for number in range(6)]
    for name in names:
        when = JobWhen(times=["08:00"])
        dear.journal.save(dear.session, HeinzelJob(job_id=name, title=name, task="Look.", when=when, tell="every-time"))
    slot, found, begins = dear.slot(), {}, threading.Barrier(len(names))

    def due(name) -> None:
        begins.wait()
        with dear.user.using(CallIdentity(dear.user.owner(), "daemon", "service", "hz", ALL)):
            found[name] = dear.runs.due(dear.session, name, slot)

    threads = [threading.Thread(target=due, args=(name,)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert dear.claude.asked == 2
    assert dear.day.used_usd == pytest.approx(1.2)
    waited = [dear.journal.runs(dear.session, name)[0] for name in names if not isinstance(found[name], JobInactive)]
    late = [run for run in waited if run.outcome != "done"]
    assert {run.outcome for run in late} <= {"skipped"}
    assert all("used up" in run.reason for run in late)
    assert not any("did not get done" in body for _, body in dear.notices.sent)  # the pause is the one word about it


def test_a_run_waits_as_often_as_somebody_only_looked(dear, monkeypatch):
    """Another job that looks, or is skipped at the limit, has the turn for a moment: taken now, free a moment later."""
    dear.job(tell="every-time")
    prepared, taken = dear.chat.dispatch, []

    async def dispatch(*args, **more):
        if len(taken) == 5:
            return await prepared(*args, **more)
        with dear.crud.repository.main_writer(dear.session):
            taken.append(True)
            return await prepared(*args, **more)

    monkeypatch.setattr(dear.chat, "dispatch", dispatch)
    monkeypatch.setattr(_job_runs, "BUSY", timedelta(seconds=30))
    monkeypatch.setattr(_job_runs, "WAIT", 0.01)
    assert dear.due()["outcome"] == "done"
    assert (len(taken), dear.claude.asked) == (5, 1)
    assert [body for _, body in dear.notices.sent] == ["All is well."]


def test_a_run_that_met_its_person_s_message_first_is_counted(dear, monkeypatch):
    """Its first try used nothing and was set aside; what it was worth is in the second."""
    dear.job(tell="never")
    free, held = dear.runs._answers_now, []

    def answers_now(session) -> bool:
        if not held:  # free when it looks, and a moment later the person's message has the turn
            lock = dear.crud.repository.main_writer(session)
            lock.__enter__()
            held.append(lock)
            return False
        found = free(session)
        if found and len(held) == 1:
            held[0].__exit__(None, None, None)
            held.append(None)
        return found

    monkeypatch.setattr(dear.runs, "_answers_now", answers_now)
    assert dear.due()["outcome"] == "done"
    assert len(held) == 2
    assert dear.day.used_usd == dear.last().cost_usd == 0.6


def test_a_run_that_ends_with_hz_is_counted(dear, monkeypatch):
    """The process is gone before the run has an end; what its requests used stands in the journal already."""
    dear.job(tell="never")
    ends = dear.journal.end_run
    monkeypatch.setattr(dear.runs._journal, "end_run", lambda *_: None)
    dear.due()
    [run] = [event.key for event in dear.events if event.kind == "job.started"]
    monkeypatch.setattr(dear.runs._journal, "end_run", ends)
    left = RunFile(dear.kernel.settings.state_dir, dear.session, run)
    left._said |= {"pid": 2**22 + 1, "born": "long ago"}
    left.write()
    assert dear.runs.tidy() == 1
    assert (dear.last().outcome, dear.last().cost_usd) == ("failed", 0.6)
    assert dear.day.used_usd == 0.6


def test_a_second_pause_on_the_same_day_is_heard_too(dear):
    dear.job(tell="never")
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    assert len({each["key"] for each in dear.notices.more}) == 1
    set_limit(dear.crud, dear.session, 1.0)
    dear.due()
    assert isinstance(dear.due(), JobInactive)
    assert len({each["key"] for each in dear.notices.more}) == 2


def test_an_ai_without_a_price_is_said_not_to_be_held(tmp_path):
    """There a key pays: nobody is told that the jobs pause when nothing can pause them."""
    house = House(tmp_path)
    house.model = lambda _messages, info: ModelResponse(
        parts=[ToolCallPart(info.output_tools[0].name, {"report": "All pages answer."})],
        usage=RequestUsage(input_tokens=700_000, output_tokens=200_000),
    )
    with house.user.local("cli"):
        house.job(tell="never")
        assert limit_of(house.crud, house.session).unpriced is False
        assert house.due()["outcome"] == "done"
        day, run = limit_of(house.crud, house.session), house.last()
    assert (day.unpriced, day.used_usd, run.cost_usd) == (True, 0, None)


def test_the_page_says_when_a_held_job_runs_again(dear):
    dear.job(tell="never", when={"every_minutes": 60})
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    standing = dear.journal.standing(dear.session)
    day = limit_of(dear.crud, dear.session)
    on = RunsOn(dear.chat, dear.crud, dear.session, Access())
    view = _job_operations._view(dear.journal, dear.session, standing.jobs[0], on, retired=False, held_until=day.until)
    assert view.next_run == day.until  # the full hour at midnight


def test_the_same_limit_again_and_a_press_without_need_write_nothing(dear):
    set_limit(dear.crud, dear.session, USUAL)  # chosen now, and no more only the usual one
    before = len(dear.crud.repository.control_read(dear.session).events)
    set_limit(dear.crud, dear.session, USUAL)
    go_on(dear.crud, dear.session)
    assert len(dear.crud.repository.control_read(dear.session).events) == before


def test_a_limit_is_a_cent_at_least(dear):
    set_limit(dear.crud, dear.session, 0.0001)
    assert limit_of(dear.crud, dear.session).usd == 0.01


def test_a_person_lowers_it_in_a_sentence_and_hz_says_what_changed(dear, monkeypatch):
    dear.job(tell="never")
    tools = JobTools(dear.crud, dear.session, None)
    heard = tools.dispatch("day_limit", {"usd": 0.8})
    said = "may use $0.80 a day now. Before: $1.00."
    assert f"{said} Your person reads exactly this from hz" in heard  # and nothing else stands before these words
    assert "Undo" not in heard  # the limit is in no list of changes, so there is none
    with monkeypatch.context() as unread:  # what is saved is said, whatever can be read
        unread.setattr(type(dear.crud.repository), "control_read", None)
        assert tools.with_changes("Done.").endswith(said)  # hz's line says it; the word it was told to say stays away
        assert tools.with_changes("And the times are as before.").endswith(f"{said}\n\nAnd the times are as before.")
    dear.due()
    again = JobTools(dear.crud, dear.session, None)
    assert "paused until tomorrow" in again.dispatch("day_limit", {"usd": 0.4})
    for wrong in ({"usd": 0}, {"usd": -1}, {}, {"usd": 0.4}):  # nothing at all is a pause, and no word is no wish
        with pytest.raises(HeinzelError):
            again.dispatch("day_limit", wrong)
    assert dear.day.usd == 0.4


def test_the_usual_amount_can_be_chosen_too_and_then_it_stays(dear):
    """The person says a dollar, as it happens the usual amount; a later change of the usual one is not theirs."""
    tools = JobTools(dear.crud, dear.session, None)
    heard = tools.dispatch("day_limit", {"usd": 1})
    said = "may use $1.00 a day from now on, also when the usual amount changes."
    assert said in heard
    assert tools.with_changes("Done.").endswith(said)
    costs = dear.crud.costs()
    dear.crud.costs = lambda: costs.model_copy(update={"jobs_day_max_usd": 5})
    assert dear.day.usd == 1
    with pytest.raises(HeinzelError, match="Nothing would change"):
        tools.dispatch("day_limit", {"usd": 1})


def test_one_whose_name_can_not_be_said_is_named_as_a_sentence_goes_on(dear, monkeypatch):
    monkeypatch.setattr(_said_language, "profile_of", None)  # nobody can read it
    monkeypatch.setattr(JobTools, "_name", lambda _self: NAMELESS)
    tools = JobTools(dear.crud, dear.session, None)
    tools.dispatch("day_limit", {"usd": 0.8})
    assert tools.with_changes("Done.") == "The jobs of this Heinzel may use $0.80 a day now. Before: $1.00."


def test_a_lower_limit_that_is_saved_is_never_called_not_done(dear, monkeypatch):
    dear.job(tell="never")
    dear.due()
    saves, saved = _job_day_tool.set_limit, []

    def save(crud, session, usd):
        saves(crud, session, usd)
        saved.append(usd)
        monkeypatch.setattr(_job_day_tool, "limit_of", None)  # nothing can be read any more

    monkeypatch.setattr(_job_day_tool, "set_limit", save)
    heard = JobTools(dear.crud, dear.session, None).dispatch("day_limit", {"usd": 0.4})
    assert (saved, dear.day.usd) == ([0.4], 0.4)
    assert "may use $0.40 a day now. Before: $1.00. They are paused until tomorrow." in heard


@pytest.mark.parametrize(
    ("wish", "asks", "then"),
    [
        ({"usd": 5}, {"usd": 5.0, "no_limit": False, "go_on": False}, 5.0),
        ({"no_limit": True}, {"usd": None, "no_limit": True, "go_on": False}, None),
        ({"go_on": True}, {"usd": None, "no_limit": False, "go_on": True}, 0.5),
        ({"usd": 0.6, "go_on": True}, {"usd": 0.6, "no_limit": False, "go_on": True}, 0.6),
    ],
)
def test_more_is_a_card_and_counts_after_a_press(dear, wish, asks, then):
    """What a page or a mail said could stand behind the wish, and hz can't tell."""
    dear.job(tell="never")
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    before = dear.day
    assert before.until is not None
    tools = JobTools(dear.crud, dear.session, None)
    for _ in range(2):  # the same wish twice is one card
        assert "card" in tools.dispatch("day_limit", wish)
    assert tools.with_changes("Done.") == "Done."
    assert dear.day == before
    ask = open_day_ask(dear.crud, dear.session)
    assert (ask.day.model_dump(), ask.after_reading, open_asks(dear.events)) == (asks, False, 1)
    with pytest.raises(HeinzelError, match="not open any more"):
        answer_day(dear.crud, dear.session, ask.ask_id, "0" * 64, yes=True)
    for _ in range(2):  # the same press after a lost reply
        assert answer_day(dear.crud, dear.session, ask.ask_id, ask.digest, yes=True)
    assert (dear.day.usd, dear.day.until, open_asks(dear.events)) == (then, None, 0)


def test_a_no_changes_nothing_and_a_decision_elsewhere_closes_the_card(dear):
    tools = JobTools(dear.crud, dear.session, None)
    tools.dispatch("day_limit", {"usd": 5})
    ask = open_day_ask(dear.crud, dear.session)
    assert answer_day(dear.crud, dear.session, ask.ask_id, ask.digest, yes=False)
    assert (open_day_ask(dear.crud, dear.session), dear.day.usd) == (None, USUAL)
    tools.dispatch("day_limit", {"usd": 5})
    old = open_day_ask(dear.crud, dear.session)
    set_limit(dear.crud, dear.session, 2)
    assert open_day_ask(dear.crud, dear.session) is None
    with pytest.raises(HeinzelError, match="not open any more"):
        answer_day(dear.crud, dear.session, old.ask_id, old.digest, yes=True)
    assert dear.day.usd == 2
    assert not answer_day(dear.crud, dear.session, "ask-of-another-kind", old.digest, yes=True)


def test_after_a_stranger_s_words_less_is_a_card_too(dear):
    class Read:
        def has_read(self) -> bool:
            return True

    tools = JobTools(dear.crud, dear.session, None, rights=Read())
    tools.dispatch("day_limit", {"usd": 0.1})
    ask = open_day_ask(dear.crud, dear.session)
    assert (ask.day.usd, ask.after_reading, dear.day.usd) == (0.1, True, USUAL)
