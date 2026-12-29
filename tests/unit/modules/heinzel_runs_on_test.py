"""Every turn tells the Heinzel what it is and where it runs, and each turn's record keeps what it ran on."""

import asyncio
import contextlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from heinzel import CurrentUser, HeinzelError, ModelOffer, UsageEntry
from heinzel.modules.heinzel import _helper_tools, _runs_on, _search_ways, _this_mac
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._mac_heat import Fan, Heat, clock
from heinzel.modules.heinzel._runs_on import BEGINS, RunsOn, another, as_it_ran, line_of, runs_on
from heinzel.modules.heinzel._session_models import BackendBinding, MessageRequest, SessionMessage
from heinzel.modules.heinzel._this_mac import Slow
from heinzel.modules.heinzel._turn_tracked import ended_as, of_answer, turns_of
from tests.unit.modules.heinzel_job_cases_test import MORNING, Life, life
from tests.unit.modules.heinzel_search_test import SITE, Web
from tests.unit.modules.user_chat_plugin_test import Plugin, Settings, service
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

IN_A_LINE = _this_mac.in_a_line
MAC = "on for 2 days 3 h; awake for 4 min after 7 h of sleep; on battery, 62%"


class Acme(Plugin):
    """Three models of a company; one takes no effort."""

    def models(self) -> list[ModelOffer]:
        return [
            ModelOffer(id="acme-fast-2", title="Acme Fast 2", thinking="adaptive"),
            ModelOffer(id="acme-slow-1", title="Acme Slow 1", thinking="budget"),
            ModelOffer(id="acme-plain-3", title="Acme Plain 3"),
        ]


class Names(FunctionModel):
    """A company that may answer with another model than the one it was asked for, and says so."""

    def __init__(self, function, model_name, itself) -> None:
        super().__init__(function, model_name=model_name)
        self.itself = itself

    async def request(self, *asked):
        answer = await super().request(*asked)
        answer.model_name = self.itself() or answer.model_name
        return answer


class Talk:
    """One chat on Acme, whose model keeps all it was sent."""

    def __init__(self, user) -> None:
        self.user, self.crud, _other = setup_chat(user)
        self.session = self.crud.new_chat("mine").session_id
        self.settings = Settings(model="acme-fast-2", effort="high")
        self.sent: list[tuple[list, str]] = []
        self.names_itself: str | None = None
        self.asked = 0
        self.steps: list[tuple[str, dict]] = []
        plugin = Acme(model_factory=lambda name: Names(self.model, name, lambda: self.names_itself))
        self.chat = service(self.crud, self.user, plugin, self.settings, [])

    def model(self, messages, info):
        self.sent.append((messages, info.instructions or ""))
        if self.steps:
            return ModelResponse(parts=[ToolCallPart(*self.steps.pop(0))])
        parts = [ToolCallPart(info.output_tools[0].name, {"report": "Answered", "summary": "Hello."})]
        return ModelResponse(parts=parts)

    def ask(self, text: str = "Which model are you?") -> SessionMessage:
        self.asked += 1
        name = f"question-{self.asked}"
        self.crud.accept(self.session, MessageRequest(request_id=name, text=text))
        return asyncio.run(self.chat.answer(self.session, name)).message

    def heard(self) -> str:
        return line_in(self.sent[-1][0])

    @property
    def events(self):
        return self.crud.repository.control_read(self.session).events

    def turns(self):
        return turns_of(self.crud, self.session, self.events)


def everything(messages) -> str:
    """All a model was sent, as one text."""
    return "\n".join(
        part.content if isinstance(part.content, str) else "\n".join(str(each) for each in part.content)
        for message in messages
        for part in message.parts
        if hasattr(part, "content")
    )


def lines_in(messages) -> list[str]:
    """Every line about itself in what a model was sent, with the time it was true at where it has one."""
    texts = (_text(each) for each in everything(messages).split("\n"))
    return [each for each in texts if BEGINS in each]


def _text(said: str) -> str:
    try:
        return json.loads(said)["text"]
    except (ValueError, LookupError, TypeError):
        return said


def line_in(messages) -> str:
    return lines_in(messages)[-1]


@pytest.fixture(autouse=True)
def mac(monkeypatch):
    monkeypatch.setattr(_runs_on, "in_a_line", lambda: MAC)


@pytest.fixture
def talk(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        yield Talk(user)


# It knows at once ---------------------------------------------------------------------------------------------------


def test_the_first_turn_knows_its_model_its_effort_the_way_and_its_mac(talk):
    talk.ask()
    [heard] = lines_in(talk.sent[0][0])
    told = f"{BEGINS}Acme Fast 2 (asked for as acme-fast-2), effort high, through acme. Your Mac: {MAC}."
    assert heard.partition("] ")[2] == told


def test_a_switch_a_moment_ago_is_in_the_very_next_turn_with_what_was_before(talk):
    talk.names_itself = "acme-fast-2-20261101"
    talk.ask()
    talk.settings.model, talk.settings.effort, talk.names_itself = "acme-slow-1", "low", "acme-slow-1"
    talk.ask()
    told = (
        "Acme Slow 1 (asked for as acme-slow-1), effort low, through acme. New since this turn; before: "
        "Acme Fast 2 (acme-fast-2-20261101), effort high, through acme."
    )
    assert told in talk.heard()
    talk.ask()
    assert "before:" not in talk.heard(), "it is no news a second time"
    assert "Acme Slow 1 (acme-slow-1), effort low" in talk.heard(), "now its provider has named it"


def test_only_the_line_changes_and_all_before_it_stays_letter_for_letter(talk):
    talk.ask()
    talk.settings.model, talk.settings.effort = "acme-slow-1", "low"
    talk.ask()
    (first, fixed), (second, fixed_later) = talk.sent
    assert fixed == fixed_later
    assert BEGINS not in fixed
    whole, again = everything(first), everything(second)
    assert again.startswith(whole), "the AI finds the talk before it again, with the line that was true then"
    was, now = lines_in(second)
    assert f"{BEGINS}Acme Fast 2" in was
    assert f"{BEGINS}Acme Slow 1" in now
    assert was.startswith("["), "each says at what time it was true"


def test_a_model_without_effort_says_that_it_takes_none(talk):
    talk.settings.model, talk.settings.effort = "acme-plain-3", None
    reply = talk.ask()
    assert "Acme Plain 3 (asked for as acme-plain-3), it takes no effort" in talk.heard()
    [ran] = talk.turns()
    assert (ran.effort, ran.takes_effort, reply.backend_binding.effort) == (None, False, None)


def test_a_thinking_model_without_a_chosen_effort_is_not_said_to_take_none(talk):
    talk.settings.effort = None
    talk.ask()
    assert "effort not known" in talk.heard()
    talk.settings.model = "acme-plain-3"
    talk.ask()
    told = talk.heard().partition("before: ")[2]
    assert told.startswith("Acme Fast 2 (acme-fast-2), effort not known, through acme.")
    talk.settings.model = "acme-fast-2"
    talk.ask()
    assert "before: Acme Plain 3, it takes no effort" in talk.heard().replace(" (acme-plain-3)", "")
    assert [(each.effort, each.takes_effort) for each in talk.turns()] == [(None, True), (None, False), (None, True)]


def test_a_fallback_is_named_with_the_model_that_was_asked_for(talk):
    talk.names_itself = "acme-plain-3"
    talk.ask()
    talk.ask()
    assert "before: acme-plain-3" in talk.heard()
    assert "(it answered although acme-fast-2 was asked for)" in talk.heard()
    assert [(each.asked_model, each.model, each.other_answered) for each in talk.turns()] == [
        ("acme-fast-2", "acme-plain-3", True)
    ] * 2


class SmallModelSearches(Web):
    """A web that is searched by a small model of its own, whose request the turn pays for."""

    def __init__(self, meter, wrote: int) -> None:
        super().__init__()
        self.meter, self.wrote = meter, wrote

    def search(self, *asked):
        entry = UsageEntry(at=datetime.now(UTC), cause="chat", model="claude-haiku-5-5", output_tokens=self.wrote)
        self.meter.record(entry, beside=True)
        return super().search(*asked)


@pytest.mark.parametrize("wrote", [1, 100_000])
def test_the_model_of_a_search_is_not_taken_for_the_one_that_answers(talk, monkeypatch, wrote):
    monkeypatch.setattr(_search_ways, "plugin_search", lambda *given: SmallModelSearches(given[-1], wrote))
    talk.steps = [("web_search", {"words": "trains to Porto"})]
    reply = talk.ask("When does the train go?")
    behind = everything(talk.sent[-1][0])
    assert f"{SITE}/1" in behind, "it did search"
    assert "haiku" not in behind.casefold()
    assert reply.used.output_tokens > wrote
    assert (reply.used.model, reply.ran_on.model) == ("acme-fast-2", "acme-fast-2")
    talk.ask()
    assert "haiku" not in everything(talk.sent[-1][0]).casefold(), "nor a turn later"
    assert "before:" not in talk.heard()
    assert [(each.model, each.other_answered) for each in talk.turns()] == [("acme-fast-2", False)] * 2


@pytest.mark.parametrize(
    ("asked", "named", "other"),
    [
        ("sonnet", "claude-sonnet-5-6", False),
        ("fable", "claude-opus-5-6", True),
        ("claude-haiku-5-5", "claude-haiku-5-5-20261007", False),
        ("anthropic/claude-haiku-5-5", "claude-haiku-5-5", False),
        ("acme-large", "acme-large-2026", False),
        ("gpt-6", "gpt-5", True),
        ("gpt-6", None, False),
        ("gpt-6", "gpt-6-mini-2026-10-01", True),
        ("gpt-6-mini", "gpt-6", True),
        ("gpt-6", "gpt-6-2026-10-01", False),
        ("gpt-6-2026-10-01", "gpt-6-2026-12-01", True),
        ("gpt-6-latest", "gpt-6-2026-12-01", False),
        ("anthropic/claude-opus-5.6", "claude-opus-5-6", False),
        ("claude-opus-5", "claude-opus-5-6", True),
        ("us.anthropic.claude-opus-5-6-20261007-v1:0", "claude-opus-5-6", False),
        ("llama3.2", "llama3.2:latest", False),
        ("qwen3", "qwen3:8b", False),
        ("qwen3:8b", "qwen3:4b", True),
        ("qwen3:8b", "qwen3:8b", False),
        ("qwen3", "qwen2.5:8b", True),
        ("qwen3", "qwen3-coder:8b", True),
    ],
)
def test_what_counts_as_another_model(asked, named, other):
    assert another(asked, named) is other


def test_claude_code_is_named_by_what_answered_last_and_goes_on_the_plan():
    binding = BackendBinding(backend="claude-code", mode="cli-model", model="sonnet", effort="medium", revision=1)
    known = runs_on(binding, None, lambda: {"sonnet": "claude-sonnet-5-6"})
    assert line_of(known, mac="") == (
        f"{BEGINS}Sonnet 5.6 (claude-sonnet-5-6 when it last answered), effort medium, "
        "through Claude Code, your person's plan."
    )
    assert "Sonnet (version not known until it has answered)" in line_of(runs_on(binding, None, dict), mac="")


def test_what_nobody_knows_is_said_as_not_known():
    said = "model not known, effort not known, through not known."
    assert line_of(RunsOn(None), mac="") == f"{BEGINS}{said}"


# Jobs and helpers ---------------------------------------------------------------------------------------------------


class Ran(Life):
    """A Heinzel on the whole kernel; keeps every text its AI was sent, that of its helpers beside it."""

    names_itself: str | None = None

    def __init__(self, kernel) -> None:
        super().__init__(kernel)
        self.sent: list[list] = []

    def model(self, messages, info):
        self.sent.append(messages)
        if not info.output_tools:
            return ModelResponse(parts=[TextPart("done")])
        return super().model(messages, info)

    def turns(self):
        return turns_of(self.crud, self.session, self.crud.repository.control_read(self.session).events)


@pytest.fixture
def pip(make_kernel):
    kernel = make_kernel(builtins=True, life=life())
    with kernel.resolve(CurrentUser).local("cli"):
        yield Ran(kernel)


def plugin_of(pip) -> Acme:
    return Acme(model_factory=lambda name: Names(pip.model, name, lambda: pip.names_itself))


def test_a_job_hears_the_model_it_runs_on_and_its_run_is_tracked(pip):
    pip.run(MORNING, "calendar", plugin=plugin_of(pip))
    heard = line_in(pip.sent[0])
    assert heard.startswith(f"{BEGINS}Acme")
    assert MAC in heard
    assert "before:" not in heard
    [ran] = pip.turns()
    assert (ran.kind, ran.job, ran.ended) == ("job", MORNING.job_id, "done")
    assert ran.asked_model.startswith("acme-")


class Tiers(Acme):
    """The same company, which says which of its models is for what."""

    def models(self) -> list[ModelOffer]:
        tiers = {"acme-fast-2": "medium", "acme-slow-1": "high", "acme-plain-3": "low"}
        return [each.model_copy(update={"level": tiers[each.id]}) for each in super().models()]


def test_a_job_with_a_model_of_its_own_hears_that_one_and_is_held_against_its_own_last_run(pip):
    def thinks(how: str) -> HeinzelJob:
        return MORNING.model_copy(update={"thinking": how})

    plugin = Tiers(model_factory=lambda name: Names(pip.model, name, lambda: None))
    pip.run(thinks("thorough"), plugin=plugin)
    pip.crud.accept(pip.session, MessageRequest(request_id="chat", text="Which model are you?"))
    asyncio.run(service(pip.crud, pip.user, plugin, Settings(), []).answer(pip.session, "chat"))
    pip.run(thinks("quick"), plugin=plugin)
    first, chat, second = pip.turns()
    assert [first.kind, chat.kind, second.kind] == ["job", "chat", "job"]
    hard, talk, easy = (line_in(each) for each in (pip.sent[0], pip.sent[1], pip.sent[2]))
    assert f"asked for as {first.asked_model}" in hard
    assert f"asked for as {second.asked_model}" in easy
    assert first.asked_model != second.asked_model
    assert "before:" not in talk, "a job's model is not what the chat had before"
    assert first.asked_model in easy.partition("before:")[2]


def test_a_fallback_in_the_middle_is_said_behind_the_next_tools_result(pip):
    pip.names_itself = "other-9"
    pip.steps = [("mcp__hz__life_day", {}), ("mcp__hz__life_day", {})]
    pip.run(MORNING, "calendar", plugin=plugin_of(pip))
    told = [each for each in lines_in(pip.sent[-1]) if "although" in each]
    assert told == [f"{BEGINS}other-9 (other-9) answers, although Acme Fast 2 was asked for."], (
        "said once, not behind every result"
    )


def test_a_helper_hears_what_it_runs_on_and_is_tracked(pip, monkeypatch):
    monkeypatch.setattr(_helper_tools, "IN_RUNS", True)
    pip.steps = [("mcp__hz__helper", {"task": "Count to three."})]
    pip.run(MORNING, "calendar", plugin=plugin_of(pip))
    theirs = next(
        each for each in pip.sent if "Count to three." in everything(each) and "Your task:" in everything(each)
    )
    assert line_in(theirs).startswith(f"{BEGINS}Acme")
    helper = next(each for each in pip.turns() if each.kind == "helper")
    assert (helper.ended, helper.access) == ("done", "acme")
    assert helper.asked_model.startswith("acme-")
    assert helper.input_tokens > 0
    assert helper.hz_version


# The record ---------------------------------------------------------------------------------------------------------


def test_a_turn_keeps_all_of_it_and_none_of_the_words(talk):
    talk.names_itself = "acme-fast-2-20261101"
    talk.ask("My secret word is Rumpelstiltskin")
    [ran] = talk.turns()
    assert (ran.kind, ran.asked_model, ran.model) == ("chat", "acme-fast-2", "acme-fast-2-20261101")
    assert (ran.effort, ran.access, ran.paid, ran.ended) == ("high", "acme", "api", "done")
    assert ran.hz_version
    assert ran.seconds is not None
    assert ran.input_tokens > 0
    assert "Rumpelstiltskin" not in ran.model_dump_json()
    [start] = [event for event in talk.events if event.kind == "interactive.started"]
    assert "Rumpelstiltskin" not in json.dumps(start.data)


def test_a_turn_that_failed_is_known_by_its_model_too(talk):
    def broken(_messages, _info):
        raise RuntimeError

    talk.model = broken
    plugin = Acme(model_factory=lambda name: FunctionModel(broken, model_name=name))
    chat = service(talk.crud, talk.user, plugin, talk.settings, [])
    talk.crud.accept(talk.session, MessageRequest(request_id="bad", text="Hello"))
    with contextlib.suppress(HeinzelError, RuntimeError):  # how it is told is another test's
        asyncio.run(chat.answer(talk.session, "bad"))
    ran = talk.turns()[-1]
    assert (ran.asked_model, ran.effort, ran.access) == ("acme-fast-2", "high", "acme")
    assert ran.ended != "done"


def test_the_time_to_the_first_word_is_taken_from_the_answer_that_has_it():
    reply = SessionMessage(id="answer-1", seq=3, role="assistant", text="Hi", status="completed", at=datetime.now(UTC))
    known = SimpleNamespace(**(dict(reply) | {"first_word_seconds": 1.4, "hz_version": "9.9.9"}))
    assert (of_answer(known)["first_word_seconds"], of_answer(known)["hz_version"]) == (1.4, "9.9.9")


@pytest.mark.parametrize(
    ("ending", "more", "ended"),
    [
        (None, {}, "done"),
        (None, {"status": "failed"}, "failed"),
        (None, {"status": "interrupted"}, "failed"),
        (None, {"status": "timeout"}, "limit"),
        (None, {"status": "expired"}, None),
        ("stopped", {}, "stopped"),
        ("time", {}, "limit"),
        ("provider", {"problem": "The provider failed the request (500); try again later."}, "failed"),
        ("provider", {"problem": "The provider refused the request (401): check the plugin's sign-in."}, "refused"),
    ],
)
def test_how_a_turn_ended_is_told_apart(ending, more, ended):
    reply = {"ending": ending, "status": "completed", "limit": None, "problem": ""} | more
    assert ended_as(SimpleNamespace(**reply)) == ended


def test_an_old_record_stays_readable_and_nothing_in_it_is_guessed(talk):
    old = {
        "id": "answer-1",
        "seq": 3,
        "role": "assistant",
        "text": "Hi",
        "status": "completed",
        "at": datetime.now(UTC),
    }
    reply = SessionMessage.model_validate(
        {key: value for key, value in old.items() if key in SessionMessage.model_fields}
    )
    found = of_answer(reply)
    assert all(found[name] is None for name in ("first_word_seconds", "hz_version", "cost_usd"))
    assert "model" not in found
    assert "takes_effort" not in found

    bound = reply.model_copy(update={"backend_binding": BackendBinding(backend="acme", mode="api", model="fast")})
    assert "takes_effort" not in of_answer(bound), "a model that thinks may have had no effort chosen"
    assert as_it_ran(bound).takes_effort is None

    with talk.crud.repository.control_writer(talk.session) as writer:
        writer.append("interactive.started", key="turn-old", turn="turn-old", data={"message_id": "old"})
    [ran] = talk.turns()
    assert (ran.asked_model, ran.model, ran.effort, ran.takes_effort, ran.hz_version, ran.ended) == (None,) * 6


# Its Mac ------------------------------------------------------------------------------------------------------------


NOW = 1_800_000_000.0


@pytest.fixture
def asleep(monkeypatch):
    """What the kernel of macOS keeps, as the test says it."""
    kept = {"kern.waketime": NOW - 240, "kern.sleeptime": NOW - 240 - 7 * 3600}
    monkeypatch.undo()
    monkeypatch.setattr(_this_mac, "_moment", kept.get)
    monkeypatch.setattr(_this_mac, "started", lambda: NOW - 2 * 86400 - 3 * 3600)
    # What a test before this one read from the real Mac, or is still reading, is not said here.
    monkeypatch.setattr(_this_mac, "_slow", None)
    monkeypatch.setattr(_this_mac, "warmth", lambda: None)
    return kept


def test_how_warm_it_is_changes_only_the_line_and_never_the_instructions(talk, monkeypatch):
    monkeypatch.setattr(_runs_on, "in_a_line", IN_A_LINE)
    for degrees in (62.0, 97.0):
        fans = (Fan(1359.0, 4900.0),)
        monkeypatch.setattr(_this_mac, "_heat", Heat(clock(), degrees, degrees + 5, 55.0, fans, 0))
        talk.ask()
    (first, told), (second, told_later) = talk.sent
    assert told == told_later
    assert "°C" not in told
    assert line_in(first).endswith("processor 62 °C, graphics 55 °C, fan 1,360 rpm (28%).")
    fine = "processor 97 °C, graphics 55 °C, fan 1,360 rpm (28%), which is fine: macOS doesn't slow it for heat."
    assert line_in(second).endswith(fine)
    assert line_in(first) in lines_in(second)  # what was said before stays letter for letter


def battery(monkeypatch, percent, plugged) -> None:
    import psutil

    found = None if percent is None else SimpleNamespace(percent=percent, power_plugged=plugged)
    monkeypatch.setattr(psutil, "sensors_battery", lambda: found, raising=False)


def test_the_line_says_since_when_it_runs_and_is_awake(asleep, monkeypatch):
    battery(monkeypatch, 62.4, plugged=False)
    assert _this_mac.in_a_line(NOW) == MAC


def test_a_mac_that_never_slept_or_whose_clock_was_put_right_says_nothing_of_sleep(asleep, monkeypatch):
    battery(monkeypatch, None, plugged=None)
    asleep["kern.waketime"] = None
    assert _this_mac.in_a_line(NOW) == "on for 2 days 3 h"
    asleep["kern.waketime"] = NOW + 500
    assert _this_mac.in_a_line(NOW) == "on for 2 days 3 h"
    asleep["kern.waketime"], asleep["kern.sleeptime"] = NOW - 240, NOW - 10
    assert _this_mac.in_a_line(NOW) == "on for 2 days 3 h; awake for 4 min"


def test_a_short_wake_at_night_does_not_pass_for_the_whole_sleep(asleep, monkeypatch):
    """After a row of short wakes macOS keeps only the last few seconds of sleep."""
    battery(monkeypatch, None, plugged=None)
    asleep["kern.sleeptime"] = asleep["kern.waketime"] - 4
    assert _this_mac.in_a_line(NOW) == "on for 2 days 3 h; awake for 4 min"


@pytest.mark.parametrize(("charges", "said"), [(True, ", charging"), (False, ", not charging"), (None, "")])
def test_whether_it_charges_is_said_only_while_it_is_fresh(asleep, monkeypatch, charges, said):
    import time

    battery(monkeypatch, 80, plugged=True)
    monkeypatch.setattr(_this_mac, "_slow", Slow(time.monotonic(), charges=charges))
    assert _this_mac.power() == f"plugged in, battery 80%{said}"
    monkeypatch.setattr(_this_mac, "_slow", Slow(time.monotonic() - 1000, charges=charges))
    assert _this_mac.power() == "plugged in, battery 80%"


@pytest.mark.parametrize(
    ("nwi", "said"),
    [
        ("Network interfaces: en1 utun4\n", "Wi-Fi"),
        ("Network interfaces: en0\n", "cable"),
        ("Network interfaces: utun4\n", ""),
        ("Network interfaces: \n", "none"),
    ],
)
def test_the_network_is_told_by_its_kind_and_never_by_its_name(asleep, monkeypatch, nwi, said):
    ports = "Hardware Port: Ethernet\nDevice: en0\n\nHardware Port: Wi-Fi\nDevice: en1\n"
    monkeypatch.setattr(_this_mac, "_says", lambda *command: nwi if "--nwi" in command else ports)
    assert _this_mac._network() == said


@pytest.mark.parametrize(
    ("batt", "charges"),
    [
        (" -InternalBattery-0 (id=1)\t80%; charging; 1:10 remaining present: true", True),
        (" -InternalBattery-0 (id=1)\t80%; discharging; 3:10 remaining present: true", False),
        (" -InternalBattery-0 (id=1)\t80%; AC attached; not charging present: true", False),
        ("Now drawing from 'AC Power'\n", None),
    ],
)
def test_what_pmset_says_of_charging(asleep, monkeypatch, batt, charges):
    monkeypatch.setattr(_this_mac, "_says", lambda *_command: batt)
    assert _this_mac._charges() is charges


def test_reading_it_takes_an_answer_at_most_five_milliseconds(asleep, monkeypatch):
    import time

    battery(monkeypatch, 62, plugged=False)
    _this_mac.in_a_line()
    took = []
    for _ in range(20):
        began = time.perf_counter()
        _this_mac.in_a_line()
        took.append(time.perf_counter() - began)
    assert sorted(took)[10] < 0.005


def test_no_program_is_started_while_an_answer_waits(asleep, monkeypatch):
    def refuse(*_command):
        raise AssertionError

    monkeypatch.setattr(_this_mac, "_says", refuse)
    monkeypatch.setattr(_this_mac, "_slow", None)
    battery(monkeypatch, 62, plugged=True)
    told = _this_mac.all_of_it(datetime.now().astimezone())
    assert {"system", "memory", "disk"} <= told.keys()
    assert "network" not in told
