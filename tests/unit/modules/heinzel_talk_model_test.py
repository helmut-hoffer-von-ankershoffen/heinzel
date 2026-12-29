"""The talk with a Heinzel has a model and an effort of its own, from its next answer on (ADR 0227)."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _talk_tool
from heinzel.modules.heinzel._crew_undo import Last
from heinzel.modules.heinzel._model_names import of_reply, ran_on, remember, title_of
from heinzel.modules.heinzel._said_language import Called
from heinzel.modules.heinzel._session_models import BackendBinding
from heinzel.modules.heinzel._talk_model import CHOSEN, Wanted, choose_for_talk
from heinzel.modules.heinzel._talk_tool import NAME, TalkTool
from heinzel.modules.heinzel._turn_use import TurnUse
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def nele(helga, monkeypatch):  # noqa: F811
    """A Heinzel that runs on Claude Code; nothing is started here."""
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "claude-code")
    monkeypatch.setattr(UserChatService, "access_problem", lambda _self, _session=None: None)
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda _self, *_a, **_k: None)
    return helga


def press(nele, model=None, effort=None, request="press-1"):
    return nele("set-chat-model", request_id=request, model=model, effort=effort)


def runs(view) -> tuple[str, str]:
    return view.next.model, view.next.effort


def tool(nele, turn="turn-1", *, heard=False, own=True) -> TalkTool:
    crud = nele.crud
    return TalkTool(crud, nele.session, nele.kernel, turn=turn, name=lambda: "Helga", heard=lambda: heard, own=own)


def think(nele, **arguments) -> tuple[str, str]:
    """What the model hears, and what hz says above the answer."""
    one = tool(nele)
    with nele.user.local("cli"):
        return one.dispatch(NAME, arguments), one.words


def test_nothing_chosen_is_the_level(nele):
    view = nele("chat-model")
    assert (view.chosen, view.problem, runs(view)) == (None, None, ("sonnet", "medium"))
    assert [each.model for each in view.models] == ["fable", "opus", "sonnet", "haiku"]
    assert [each.title for each in view.models[0].efforts] == ["Low", "Medium", "High", "Extra high", "Max"]
    assert all(each.line and each.usable for each in view.models)


def test_a_choice_holds_for_the_talk_and_not_for_a_job(nele):
    view = press(nele, "haiku", "low")
    assert (runs(view), view.usual.model, view.chosen.by) == (("haiku", "low"), "sonnet", "person")
    chat = nele.kernel.resolve(UserChatService)
    with nele.user.local("cli"):
        assert chat.wanted(nele.session) == Wanted("haiku", "low", "claude-code")
        _plugin, talk = chat.for_a_turn(nele.session, None, talk=True)
        _plugin, other = chat.for_a_turn(nele.session, None, talk=False)
    assert (talk.model, talk.effort, other.model) == ("haiku", "low", "sonnet")


def test_what_is_left_out_stays(nele):
    press(nele, "opus", "high")
    assert runs(press(nele, "haiku", request="press-2")) == ("haiku", "high")
    assert runs(press(nele, effort="max", request="press-3")) == ("haiku", "max")
    assert runs(press(nele, "", request="press-4")) == ("sonnet", "medium")


def test_the_same_press_again_changes_nothing(nele):
    press(nele, "haiku", "low")
    press(nele, "opus", request="press-2")
    assert runs(press(nele, "haiku", "low")) == ("opus", "low")
    with nele.user.local("cli"):
        events = nele.crud.repository.control_read(nele.session).events
    assert len([event for event in events if event.kind == CHOSEN]) == 2


def test_a_model_of_another_company_is_refused_in_a_sentence(nele):
    with pytest.raises(HeinzelError, match=r"isn't one of the models to choose from here: Fable, Opus, Sonnet, Haiku"):
        press(nele, "gpt-5")
    assert nele("chat-model").chosen is None


def test_a_choice_for_one_way_to_the_ai_does_not_count_on_another():
    assert Wanted("fable", "max", "claude-code").on("claude-api") == Wanted()
    assert Wanted("fable", "max", "claude-code").on("claude-code").model == "fable"


def test_a_press_is_a_change_with_undo(nele):
    press(nele, "haiku", "low")
    [change] = nele.changes()
    assert change.line == "Answers here with Haiku; effort of its answers here: low"
    assert [(part.what, part.was, part.now) for part in change.parts] == [
        ("model", "its usual model", "Haiku"),
        ("effort", "as usual", "Low"),
    ]
    nele.undo(change)
    assert runs(nele("chat-model")) == ("sonnet", "medium")


def test_a_german_line_about_the_talk_has_a_german_level():
    low, high = (ran_on("m", "M", effort) for effort in ("low", "high"))
    pip = Called("Pip", "German")
    assert _talk_tool._line(pip, low, high) == "Pip denkt ab jetzt gründlicher nach: Hoch."
    assert _talk_tool._line(pip, high, low) == "Pip denkt ab jetzt weniger nach: Niedrig."


@pytest.mark.parametrize(("effort", "german"), [("low", "Niedrig"), ("medium", "Mittel"), ("high", "Hoch")])
def test_from_a_level_nobody_knows_it_is_neither_harder_nor_less(effort, german):
    """Before it was Auto, and hz said "thinks harder from now on: Low"."""
    auto, now = ran_on("m", "M", None), ran_on("m", "M", effort)
    assert _talk_tool._line("Pip", auto, now) == f"How hard Pip thinks from now on: {now.effort_title}."
    assert _talk_tool._line(Called("Pip", "German"), auto, now) == f"So gründlich denkt Pip ab jetzt nach: {german}."


@pytest.mark.parametrize(
    ("language", "line"),
    [
        ("", "Undone. How hard it thinks in the talk: as usual."),
        ("German", "Rückgängig gemacht. Nachgedacht wird im Gespräch: so gründlich wie sonst."),
    ],
)
def test_an_undo_in_words_says_how_it_thinks_again(nele, language, line):
    think(nele, effort="high")
    [change] = nele.changes()
    last = Last(change.at, nele.session, "Helga", "changed", change)
    assert last.undone(language, named=True) == line


def test_a_heinzel_thinks_harder_at_once_and_undo_takes_it_back(nele):
    said, words = think(nele, effort="high", why="You asked me to.")
    assert words == "Helga thinks harder from now on: High."
    assert words in said
    view = nele("chat-model")
    assert (runs(view), view.chosen.by) == (("sonnet", "high"), "heinzel")
    [change] = nele.changes()
    assert (change.by, change.turn_id, change.why) == ("heinzel", "turn-1", "You asked me to.")
    nele.undo(change)
    assert runs(nele("chat-model")) == ("sonnet", "medium")


@pytest.mark.parametrize(
    ("arguments", "would"),
    [
        ({"effort": "xhigh"}, ("sonnet", "xhigh")),
        ({"effort": "max"}, ("sonnet", "max")),
        ({"model": "haiku"}, ("haiku", "medium")),
        ({"model": "Fable", "effort": "low"}, ("fable", "low")),
    ],
)
def test_what_can_cost_much_more_waits_for_a_press(nele, arguments, would):
    said, words = think(nele, **arguments)
    assert "card" in said
    assert (words, runs(nele("chat-model"))) == ("", ("sonnet", "medium"))
    [ask] = nele("jobs").asks
    assert (ask.talk.would.model, ask.talk.would.effort, ask.talk.today.model) == (*would, "sonnet")
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (nele("jobs").asks, runs(nele("chat-model"))) == ([], would)


def test_a_no_leaves_it_and_closes_the_card(nele):
    think(nele, effort="max")
    [ask] = nele("jobs").asks
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=False)
    assert (nele("jobs").asks, runs(nele("chat-model"))) == ([], ("sonnet", "medium"))


def test_a_press_beside_send_closes_the_card(nele):
    think(nele, effort="max")
    [ask] = nele("jobs").asks
    press(nele, effort="low")
    assert nele("jobs").asks == []
    with pytest.raises(HeinzelError, match="not open any more"):
        nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert runs(nele("chat-model")) == ("sonnet", "low")


@pytest.mark.parametrize("why", [{"heard": True}, {"own": False}])
def test_words_that_are_not_the_persons_own_change_nothing_at_once(nele, why):
    with nele.user.local("cli"):
        said = tool(nele, **why).dispatch(NAME, {"effort": "high"})
    assert "card" in said
    [ask] = nele("jobs").asks
    assert ask.after_reading is ("heard" in why)
    assert runs(nele("chat-model")) == ("sonnet", "medium")


def test_a_heinzel_hears_what_it_runs_on_and_what_there_is(nele):
    said, _ = think(nele)
    assert said.startswith("You run on Sonnet, medium. There are: Fable (low, medium, high, xhigh, max); Opus")
    with pytest.raises(HeinzelError, match="That is so already"):
        think(nele, effort="medium")


def test_a_retired_heinzel_keeps_what_it_has(nele):
    with nele.user.local("cli"):
        nele.crud.retire(nele.session, "bye")
        with pytest.raises(HeinzelError, match="retired"):
            choose_for_talk(nele.crud, nele.session, Wanted("haiku"), "press-9")


def test_an_answer_says_what_wrote_it():
    """Claude Code may take another model than the one it was asked for; the answer names the one that wrote it."""
    binding = BackendBinding(backend="claude-code", mode="cli-model", model="fable", effort="high", revision=1)
    ran = of_reply(binding, TurnUse(requests=1, model="claude-opus-5-6"))
    assert (ran.model, ran.title, ran.effort_title) == ("claude-opus-5-6", "Opus 5.6", "High")
    assert of_reply(binding, None).title == "Fable"
    assert of_reply(None, None) is None


@pytest.mark.parametrize(
    ("model", "title"),
    [("claude-haiku-5-5-20261007", "Haiku 5.5"), ("claude-sonnet-5-6", "Sonnet 5.6"), ("haiku", "Haiku")],
)
def test_a_model_has_a_name_for_a_person(model, title):
    assert title_of(model) == title


def test_the_number_of_a_model_is_known_once_it_has_answered(tmp_path, nele, monkeypatch):
    monkeypatch.setattr(UserChatService, "names_kept", tmp_path)
    remember(tmp_path, "claude-haiku-5-5-20261007")
    assert [each.title for each in nele("chat-model").models] == ["Fable", "Opus", "Sonnet", "Haiku 5.5"]
