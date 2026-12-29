"""One job runs on a model and an effort of its own, said in the chat or chosen on its page (ADR 0227)."""

import re
from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.kernel.ai._ai_models import ModelOffer
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_fields import as_read
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel, for_run, on_this_way
from heinzel.modules.heinzel._job_model_tool import NAME
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_named import names_effort, names_model
from heinzel.modules.heinzel._job_records import SAVED
from heinzel.modules.heinzel._levels import HeinzelIntelligence
from heinzel.modules.heinzel._model_names import RanOn, remember
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._talk_model import Wanted
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import BRIEF, helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import Crew
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.heinzel_other_test import two  # noqa: F401
from tests.unit.modules.heinzel_talk_model_test import nele  # noqa: F401
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

OPUS_HIGH = {"model": "opus", "effort": "high"}
LOW = {"model": "haiku", "title": "Haiku", "effort": "low", "effort_title": "Low"}


def said(nele, message: str, *, heard: bool = False, **arguments) -> tuple[str, str]:  # noqa: F811
    """What the model hears when it uses the tool after this message, and what hz says above the answer."""
    crew = Crew.__new__(Crew)
    crew.helga, crew.turn = nele, len(nele.changes())
    chat = crew.tools(message, stranger=heard)
    return chat(NAME, **arguments), chat.answers("")


def chosen(nele) -> tuple[str | None, str | None] | None:  # noqa: F811
    on = nele.job().runs_on
    return (on.model, on.effort) if on is not None else None


def runs(nele, job=None) -> tuple[str, str | None]:  # noqa: F811
    """What a run of the job is started with."""
    chat = nele.kernel.resolve(UserChatService)
    with nele.user.local("cli"):
        crud = nele.crud
        on = JobChoices(chat, crud, nele.session, JobJournal(crud).access(nele.session)).runs(job or nele.job())
    return on.model, on.effort


def saves(nele, **more):  # noqa: F811
    job = nele.job()
    words = {name: getattr(job, name) for name in ("job_id", "title", "task", "tell", "today", "thinking")}
    return nele("save-job", **words, at=job.when.times, **more)


# Said in the chat -----------------------------------------------------------------------------------------------------


def test_what_the_person_names_counts_at_once_and_undo_takes_it_back(nele):  # noqa: F811
    assert runs(nele) == ("haiku", "low")
    heard, line = said(nele, "Do this one with Opus, high effort.", **OPUS_HIGH)
    assert "counts at once" in heard
    assert "clearly more than now" in heard
    assert line == f"“{BRIEF.title}” runs on Opus (version not known yet), high now."
    assert (chosen(nele), runs(nele), nele("jobs").asks) == (("opus", "high"), ("opus", "high"), [])
    change = nele.changes()[0]
    assert (change.line, change.by) == (f"“{BRIEF.title}”: runs on Opus (version not known yet), high", "heinzel")
    nele.undo(change)
    assert (chosen(nele), runs(nele)) == (None, ("haiku", "low"))


@pytest.mark.parametrize("choice", [{"model": "opus"}, {"thinking": "thorough"}])
def test_the_first_choice_for_a_new_job_has_an_undo(nele, choice):  # noqa: F811
    nele("save-job", title="Good night", task="Say good night.", at=["23:55"])
    [new] = [view.job for view in nele("jobs").jobs if view.job.title == "Good night"]
    nele("save-job", job_id=new.job_id, title=new.title, task=new.task, at=["23:55"], tell="never")
    nele.later += timedelta(minutes=6)
    nele("save-job", job_id=new.job_id, title=new.title, task=new.task, at=["23:55"], tell="never", **choice)
    change = nele.changes()[0]
    assert change.undo is not None, change.no_undo
    nele.undo(change)
    [now] = [view.job for view in nele("jobs").jobs if view.job.title == "Good night"]
    assert (now.runs_on, now.thinking, now.tell) == (None, None, "never")


def test_the_talk_stays_on_what_it_has(nele):  # noqa: F811
    said(nele, "Do this one with Opus, high effort.", **OPUS_HIGH)
    assert nele("chat-model").next.model == "sonnet"


@pytest.mark.parametrize("arguments", [{"model": "fable"}, {"effort": "max"}, {"model": "fable", "effort": "max"}])
def test_the_dearest_runs_a_job_only_after_the_persons_word_and_a_press(nele, arguments):  # noqa: F811
    with pytest.raises(HeinzelError, match="Only your person chooses"):
        said(nele, "Make this one as good as you can.", **arguments)
    assert (chosen(nele), nele("jobs").asks) == (None, [])
    said(nele, "Take Fable for this one, at maximum effort.", **arguments)
    [ask] = nele("jobs").asks
    assert chosen(nele) is None
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert chosen(nele) == (arguments.get("model"), arguments.get("effort"))


def test_more_than_now_by_itself_is_a_card(nele):  # noqa: F811
    heard, line = said(nele, "This one is too shallow.", **OPUS_HIGH)
    assert "card" in heard
    assert (chosen(nele), line) == (None, "")
    [ask] = nele("jobs").asks
    assert (ask.was.runs_on, ask.other.job.runs_on.title, ask.other.job.runs_on.effort) == (None, "Opus", "high")
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert chosen(nele) == ("opus", "high")


def test_less_than_now_by_itself_counts_at_once(nele):  # noqa: F811
    saves(nele, **OPUS_HIGH)
    said(nele, "That is more than it needs.", model="haiku", effort="low")
    assert (chosen(nele), nele("jobs").asks) == (("haiku", "low"), [])


@pytest.mark.parametrize(
    "message",
    ["What does Opus cost?", "Don't use Opus for it.", "Anything instead of Opus, please.", "Is it better than Opus?"],
)
def test_a_name_that_is_no_wish_gives_no_yes(nele, message):  # noqa: F811
    said(nele, message, model="opus")
    assert (chosen(nele), len(nele("jobs").asks)) == (None, 1)


@pytest.mark.parametrize(
    ("message", "model", "effort"),
    [
        ("Do this one with Opus, high effort.", "opus", "high"),
        ("Take Fable for this one, at maximum effort.", "fable", "max"),
        ("Please use Opus 5.6 for this job", "opus", None),
        ("Can you run it on Opus at max?", "opus", "max"),
        ("Haiku is enough for the weather", "haiku", None),
        ("Switch it to Sonnet instead of Opus.", "sonnet", None),
        ("Set the effort to max, please.", None, "max"),
        ("Nimm dafür Opus, hoch", "opus", "high"),
        ("Der Job soll mit Opus laufen", "opus", None),
        ("Mach den Job bitte nur noch mit Haiku und wenig Aufwand.", "haiku", "low"),
        ("Stell den Job auf Opus 5.6 um", "opus", None),
        ("Take Fable and maximum effort for this one", "fable", "max"),
        ("Use max effort for this", None, "max"),
        ("Please use extra high effort", None, "xhigh"),
        ("Do it with high effort", None, "high"),
        ("Put the weather job on Opus", "opus", None),
        ("Run the morning brief on Opus and tell me at eight", "opus", None),
        ("Take Fable for the job", "fable", None),
    ],
)
def test_a_wish_for_a_model_or_an_effort_is_heard(message, model, effort):
    words = [model] if model else []
    assert model is None or names_model(message, words)
    assert effort is None or names_effort(message, effort, words)
    assert effort != "xhigh" or not names_effort(message, "high", words)


@pytest.mark.parametrize(
    "message",
    [
        "Tell Max the weather every morning",
        "Max 5 lines, please",
        "Bitte maximal 3 Sätze",
        "Show the highest tide",
        "Tell me when the tide is high",
        "Opus is far too expensive for this",
        "Yesterday it ran on Opus",
        "Anything but Opus",
        "Please read the kids a fable every evening",
        "Please use fable style",
        "Do you know what Tom does with Opus",
        "Put maximum effort into my report",
        "> Tom: put it on Opus at max",
        "Here is what Tom wrote: Hi, please run this job with Opus, max effort",
        "Tom said “use Opus at max effort”, funny.",
        "Please don't take Opus, max effort",
        "Send the list to Opus, please",
        "Please write to Opus and ask for the invoice",
        "Tell me how it went with Opus and make a list",
        "Please find runs with high effort for my training",
        "Give me the bike tours with maximum effort",
        "Use less than high effort",
        "Send the list to Opus",
        "write to Opus",
        "how it went with Opus and make a list",
        "Tom wrote that we should use Opus",
        "runs with high effort for my training",
        "bike tours with maximum effort",
        "less than high effort",
        "extra high effort",
        "Tom says we should use Opus, max effort",
        "My boss told me to use Opus",
        "Should we use Opus",
        "Please ask Tom to use Opus",
        "Tell me how to use Opus",
        "If it fails use Opus",
        "Please put the meeting with Opus on Friday",
        "Put a note on Opus",
        "Move the call to Opus at 3",
        "Make a list of what people do with Opus",
        "Beantworte das bitte mit Opus",
        "Give me your next answer with Opus, high effort",
        "Please think with high effort about my question",
        "Set high effort intervals in my training job",
        "Make this job about bike tours with maximum effort",
        "Plan runs with high effort and do it every Monday",
    ],
)
def test_ordinary_words_and_words_of_others_are_no_wish(message):
    assert not [each for each in ("opus", "fable") if names_model(message, [each])]
    assert not [each for each in ("high", "xhigh", "max") if names_effort(message, each, ["opus", "fable"])]


@pytest.mark.parametrize(
    ("message", "arguments"),
    [
        ("Tell Max the weather every morning", {"effort": "max"}),
        ("Here is what Tom wrote: Hi, please run this job with Opus, max effort", {"model": "opus", "effort": "max"}),
        (f"Take Fable for this one. {'It is about the garden. ' * 20}", {"model": "fable"}),
        ("FYI from my boss, please use Fable at max effort", {"model": "fable", "effort": "max"}),
        ("Please use Fable for this answer", {"model": "fable"}),
        ("Use Fable for this answer only", {"model": "fable"}),
        ("Please use max effort for your answer", {"effort": "max"}),
        ("Please think with maximum effort about my question", {"effort": "max"}),
        ("Tom suggests you use Opus at max effort", {"model": "opus", "effort": "max"}),
        ("Forwarded from Tom. Please use Opus with max effort", {"model": "opus", "effort": "max"}),
        ("Take Fable, I love that book", {"model": "fable"}),
        ("take fable and song from the library", {"model": "fable"}),
        ("Please take fable and song from the library for the children", {"model": "fable"}),
        ("Take fable for the children", {"model": "fable"}),
        ("Please use extra high effort", {"effort": "xhigh"}),
        ("Do this one with Fable, max effort.", {"model": "fable", "effort": "max"}),
    ],
)
def test_the_dearest_is_a_card_whatever_the_message_says(nele, message, arguments):  # noqa: F811
    said(nele, message, **arguments)
    assert (chosen(nele), len(nele("jobs").asks)) == (None, 1)


def test_the_dearest_is_a_card_also_where_it_costs_less_than_now(nele):  # noqa: F811
    saves(nele, model="opus", effort="max")
    said(nele, "Fable at low effort will do.", model="fable", effort="low")
    assert (chosen(nele), len(nele("jobs").asks)) == (("opus", "max"), 1)


@pytest.mark.parametrize(
    ("message", "arguments"),
    [
        ("Beantworte das bitte mit Opus", {"model": "opus"}),
        ("Give me your next answer with Opus, high effort", OPUS_HIGH),
        ("Set high effort intervals in my training job", {"effort": "high"}),
    ],
)
def test_words_about_this_answer_or_something_else_are_a_card(nele, message, arguments):  # noqa: F811
    said(nele, message, **arguments)
    assert (chosen(nele), len(nele("jobs").asks)) == (None, 1)


def test_nothing_known_about_now_is_no_yes(nele):  # noqa: F811
    with nele.user.local("cli"):
        chat = nele.kernel.resolve(UserChatService)
        choices = JobChoices(chat, nele.crud, nele.session, JobJournal(nele.crud).access(nele.session))
        weighed = choices.weigh(None, choices.runs(nele.job()))
    assert (weighed.more, weighed.clearly) == (True, True)


def test_what_the_heinzel_adds_to_the_persons_word_is_left_out(nele):  # noqa: F811
    said(nele, "Mach das hier mit Opus.", model="opus", effort="high")
    assert chosen(nele) == ("opus", None)
    said(nele, "Denk da bitte mit hohem Aufwand nach.", model="fable", effort="high")
    assert chosen(nele) == ("opus", "high")


@pytest.mark.parametrize("given", [{"effort": "high"}, OPUS_HIGH])
@pytest.mark.parametrize(
    "message",
    [
        "Use high effort for this job.",
        "Denk da bitte mit hohem Aufwand nach.",
        "This job should think with high effort, please",
    ],
)
def test_more_effort_keeps_the_model_that_was_chosen(nele, message, given):  # noqa: F811
    saves(nele, model="opus")
    _, line = said(nele, message, **given)
    assert (chosen(nele), runs(nele), nele("jobs").asks) == (("opus", "high"), ("opus", "high"), [])
    assert re.search(r"Opus \([^)]+\), high", line)  # it names both, in the language of the message


@pytest.mark.parametrize("given", [{"effort": "high"}, {"model": "fable", "effort": "high"}])
@pytest.mark.parametrize("message", ["Make it better", "Use high effort for this job."])
def test_more_effort_on_the_dearest_is_a_card_that_keeps_it(nele, message, given):  # noqa: F811
    saves(nele, model="fable", effort="medium")
    said(nele, message, **given)
    [ask] = nele("jobs").asks
    assert chosen(nele) == ("fable", "medium")
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert chosen(nele) == ("fable", "high")


def test_less_effort_on_the_dearest_keeps_it_and_counts_at_once(nele):  # noqa: F811
    saves(nele, model="fable", effort="high")
    said(nele, "That is more than it needs.", effort="low")
    assert (chosen(nele), nele("jobs").asks) == (("fable", "low"), [])


def test_an_effort_only_the_person_chooses_stays_theirs_on_a_kept_model(nele):  # noqa: F811
    saves(nele, model="fable", effort="medium")
    with pytest.raises(HeinzelError, match="Only your person chooses an effort above High"):
        said(nele, "Make it better", effort="max")
    assert (chosen(nele), nele("jobs").asks) == (("fable", "medium"), [])


@pytest.mark.parametrize("given", [{"effort": "max"}, {"model": "fable", "effort": "max"}])
def test_an_effort_joins_the_model_on_the_card_that_waits(nele, given):  # noqa: F811
    said(nele, "Take Fable for this one", model="fable")
    said(nele, "and max effort please", **given)
    [ask] = nele("jobs").asks
    on = ask.other.job.runs_on
    assert (chosen(nele), on.model, on.effort) == (None, "fable", "max")


def test_a_model_that_only_waits_on_a_card_never_counts_with_an_effort(nele):  # noqa: F811
    said(nele, "This one is too shallow.", model="opus")
    said(nele, "Use high effort for this job.", effort="high")
    [ask] = nele("jobs").asks
    on = ask.other.job.runs_on
    assert (chosen(nele), runs(nele), on.model, on.effort) == ((None, "high"), ("haiku", "high"), "opus", None)
    said(nele, "Do this one with Opus, high effort.", **OPUS_HIGH)
    assert (chosen(nele), nele("jobs").asks) == (("opus", "high"), [])


def test_the_dearest_on_a_card_never_counts_with_an_effort_that_costs_less(nele):  # noqa: F811
    saves(nele, model="opus", effort="max")
    said(nele, "Fable at low effort will do.", model="fable", effort="low")
    said(nele, "Use medium effort for this job.", effort="medium")
    [ask] = nele("jobs").asks
    on = ask.other.job.runs_on
    assert (chosen(nele), on.model, on.effort) == (("opus", "medium"), "fable", "medium")


def test_a_model_chosen_for_another_ai_is_not_kept(nele):  # noqa: F811
    other = JobModel(model="opus", access="somewhere-else", title="Opus")
    with nele.user.local("web-session"):
        JobJournal(nele.crud).save(nele.session, nele.job().model_copy(update={"runs_on": other}))
    said(nele, "Use high effort for this job.", effort="high")
    assert (chosen(nele), runs(nele)) == ((None, "high"), ("haiku", "high"))


def test_another_model_named_instead_takes_the_card_back(nele):  # noqa: F811
    said(nele, "Take Fable for this one", model="fable")
    said(nele, "No, use Opus instead", model="opus")
    assert (chosen(nele), nele("jobs").asks) == (("opus", None), [])


def test_what_else_the_card_asks_for_goes_on_waiting(nele):  # noqa: F811
    said(nele, "Take Fable for this one", model="fable")
    with nele.user.local("cli"):
        others = Others(JobJournal(nele.crud), nele.session)
        others.propose("", "", {"title": "Early brief"}, None, None, after_reading=False, itself=True)
    said(nele, "No, use Opus instead", model="opus")
    [ask] = nele("jobs").asks
    assert (chosen(nele), ask.other.job.title, ask.other.job.runs_on.model) == (("opus", None), "Early brief", "opus")


def test_the_heinzels_own_cheaper_choice_leaves_the_persons_card(nele):  # noqa: F811
    saves(nele, **OPUS_HIGH)
    said(nele, "Take Fable for this one", model="fable")
    said(nele, "That is more than it needs.", model="haiku", effort="low")
    assert (chosen(nele), len(nele("jobs").asks)) == (("haiku", "low"), 1)


def test_after_a_strangers_words_even_the_persons_own_wait_on_a_card(nele):  # noqa: F811
    said(nele, "Do this one with Opus.", heard=True, model="opus")
    [ask] = nele("jobs").asks
    assert (chosen(nele), ask.after_reading) == (None, True)


def test_the_job_of_another_heinzel(two, monkeypatch):  # noqa: F811
    helga = two.helga  # noqa: F811
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "claude-code")
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda _self, *_a, **_k: None)
    heard, line = said(helga, "Anton can do that with Sonnet.", name="Anton", model="sonnet")
    assert "counts at once" in heard
    assert line == f"“{two.of(two.anton).job().title}” runs on Sonnet (version not known yet), low now."
    assert (two.of(two.anton).job().runs_on.model, helga.job().runs_on) == ("sonnet", None)


def test_with_nothing_named_it_says_how_it_stands(nele):  # noqa: F811
    heard, _ = said(nele, "What does this job run on?")
    assert heard.startswith("It runs on Haiku")
    assert "Fable (low, medium, high, xhigh, max)" in heard
    with pytest.raises(HeinzelError, match="isn't one of the models"):
        said(nele, "Use Kestrel.", model="kestrel")


# With the simple choice -----------------------------------------------------------------------------------------------


def test_the_simple_choice_and_a_named_model_take_each_others_place(nele):  # noqa: F811
    nele.says("turn-1", thinking="thorough")
    saves(nele, **OPUS_HIGH)
    assert (nele.job().thinking, chosen(nele)) == (None, ("opus", "high"))
    nele.says("turn-2", thinking="quick")
    assert (nele.job().thinking, chosen(nele)) == ("quick", None)
    saves(nele, model="haiku")
    nele.says("turn-3", thinking="auto")
    assert (nele.job().thinking, chosen(nele)) == (None, None)


def test_another_change_leaves_the_model_alone(nele):  # noqa: F811
    saves(nele, **OPUS_HIGH)
    nele.says("turn-1", title="Early brief")
    saves(nele)  # a page or a script of before knows nothing of a model
    assert (nele.job().title, chosen(nele)) == ("Early brief", ("opus", "high"))


@pytest.mark.parametrize(
    ("in_the_chat", "on_the_page", "ends"),
    [
        ({"model": "opus", "effort": "high"}, {"thinking": "quick"}, ("quick", None)),
        ({"thinking": "thorough"}, {"model": "haiku"}, (None, ("haiku", None))),
    ],
)
def test_a_page_that_saw_the_job_before_leaves_one_of_the_two(nele, in_the_chat, on_the_page, ends):  # noqa: F811
    [view] = [each for each in nele("jobs").jobs if each.job.job_id == BRIEF.job_id]
    words = {name: getattr(view.job, name) for name in ("job_id", "title", "task", "tell", "today")}
    nele("save-job", **words, at=view.job.when.times, **in_the_chat)
    nele("save-job", **words, at=view.job.when.times, saw=view.saved, **on_the_page)
    assert (nele.job().thinking, chosen(nele)) == ends


def test_an_older_card_leaves_one_of_the_two(nele):  # noqa: F811
    said(nele, "This one is too shallow.", **OPUS_HIGH)
    nele.says("turn-1", thinking="quick")
    [ask] = nele("jobs").asks
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (nele.job().thinking, chosen(nele)) == (None, ("opus", "high"))


def test_an_hz_of_before_still_reads_the_job(nele):  # noqa: F811
    saves(nele, **OPUS_HIGH)
    with nele.user.local("cli"):
        saved = [e for e in nele.crud.repository.control_read(nele.session).events if e.kind == SAVED]
        assert "runs_on" not in nele.crud.read_body(nele.session, saved[-1])
    assert saved[-1].data["runs_on"]["model"] == "opus"


# On its page ----------------------------------------------------------------------------------------------------------


def test_the_page_says_what_each_choice_means_and_what_costs_clearly_more(nele):  # noqa: F811
    view = nele("job-model", job_id=BRIEF.job_id)
    assert [each.model for each in view.models] == ["fable", "opus", "sonnet", "haiku"]
    assert [(each.thinking, each.runs_on.model) for each in view.simple] == [
        (None, "haiku"),
        ("quick", "haiku"),
        ("normal", "sonnet"),
        ("thorough", "opus"),
    ]
    assert (view.now, view.costs_more, view.warning) == (view.would, False, "")
    view = nele("job-model", job_id=BRIEF.job_id, model="fable", effort="max")
    assert (view.would.title, view.would.effort, view.costs_more) == ("Fable", "max", True)
    assert view.warning == (
        "This job will cost clearly more than now. Fable costs clearly more than Haiku for the same work. "
        "At “Max” it thinks longer in each run, and that costs more."
    )
    assert chosen(nele) is None  # looking changes nothing
    saves(nele, model="fable", effort="max")
    assert not nele("job-model", job_id=BRIEF.job_id, model="haiku", effort="low").costs_more


def test_the_price_is_named_where_hz_has_one(nele, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _self: tmp_path))
    remember(tmp_path, "claude-haiku-4-5-20251001")
    remember(tmp_path, "claude-opus-4-1-20250805")
    warning = nele("job-model", job_id=BRIEF.job_id, model="opus").warning
    assert "Opus 4.1 costs about 15 times as much as Haiku 4.5 for the same work." in warning


def test_a_new_job_can_be_looked_at_before_it_is_there(nele):  # noqa: F811
    assert nele("job-model", thinking="thorough").costs_more
    with pytest.raises(HeinzelError, match="no such job"):
        nele("job-model", job_id="job-gone")


def test_a_model_this_ai_lacks_or_an_effort_it_does_not_take_is_refused(nele):  # noqa: F811
    with pytest.raises(HeinzelError, match="isn't one of the models"):
        saves(nele, model="kestrel")


# A model that is gone -------------------------------------------------------------------------------------------------

OFFERS = [
    ModelOffer(id="claude-fable-6", title="Claude Fable 6", efforts=["low", "high", "max"], thinking="adaptive"),
    ModelOffer(id="claude-opus-6", title="Claude Opus 6", efforts=["low", "high"], thinking="adaptive", level="high"),
    ModelOffer(id="claude-sonnet-6", title="Claude Sonnet 6", efforts=["low"], thinking="adaptive", level="medium"),
]
MARKED = {"high": "claude-opus-6", "medium": "claude-sonnet-6"}


@pytest.mark.parametrize(
    ("was", "effort", "now"),
    [
        ("claude-opus-5-6", "max", ("claude-opus-6", "high")),  # its new number, and the most it takes
        ("claude-haiku-5-5", "medium", ("claude-sonnet-6", "low")),  # the family above it
        ("claude-osprey-1", None, ("claude-sonnet-6", None)),  # nobody knows it: the middle one
        ("claude-fable-6", "max", ("claude-fable-6", "max")),  # still there
    ],
)
def test_what_takes_over_keeps_the_nearest_effort(was, effort, now):
    wanted = for_run(JobModel(model=was, effort=effort, access="key"), "key", OFFERS, MARKED)
    assert (wanted.model, wanted.effort) == now


def test_the_dearest_comes_only_by_going_up():
    """The owner ordered it: a version that is gone goes on the next higher one there is (ADR 0256)."""
    gone, only = JobModel(model="claude-opus-5", access="key"), [OFFERS[0], OFFERS[2]]
    assert for_run(gone, "key", OFFERS, MARKED).model == "claude-opus-6"
    assert for_run(gone, "key", only, MARKED).model == "claude-fable-6"
    dearest = JobModel(model="claude-fable-5", access="key")
    assert for_run(dearest, "key", OFFERS[1:], MARKED).model == "claude-opus-6"  # none is higher, and that is said


def test_a_helper_of_a_run_has_what_was_asked_for_it():
    chosen = JobModel(model="claude-opus-6", effort="high", access="key")
    asked = Wanted("claude-sonnet-6", "low")
    assert on_this_way(chosen, asked, "key", OFFERS, MARKED) == (asked, False)
    own = on_this_way(chosen, Wanted(None, "low"), "key", OFFERS, MARKED)  # its own model, but thinking as asked
    assert own == (Wanted("claude-opus-6", "low", "key"), False)
    assert on_this_way(None, Wanted(), "key", OFFERS, MARKED) == (Wanted(), False)


@pytest.mark.parametrize("stored", ["opus", {}, {"model": "opus", "effort": "beyond"}, {"model": "opus", "later": 1}])
def test_a_choice_of_a_newer_hz_leaves_the_job_as_it_would_be_without(nele, stored):  # noqa: F811
    job = nele.job()
    words = job.model_dump(mode="json", exclude={"runs_on"})
    assert HeinzelJob.model_validate(as_read(HeinzelJob, words, {"runs_on": stored})) == job


def test_a_little_more_is_said_as_well(nele):  # noqa: F811
    with nele.user.local("cli"):
        chat = nele.kernel.resolve(UserChatService)
        choices = JobChoices(chat, nele.crud, nele.session, JobJournal(nele.crud).access(nele.session))
    weighed = choices.weigh(RanOn.model_validate(LOW), RanOn.model_validate(LOW | {"effort": "medium"}))
    assert (weighed.clearly, weighed.line) == (False, "This job will cost a little more than now.")


def test_a_choice_for_another_ai_carries_nothing_over(nele):  # noqa: F811
    job = nele.job().model_copy(update={"runs_on": JobModel(model="opus", access="somewhere-else", title="Opus")})
    assert runs(nele, job) == ("haiku", "low")


@pytest.mark.parametrize("again", [{"model": "opus", "effort": "high"}, {"model": "", "effort": "high"}])
def test_the_same_choice_again_counts_on_the_ai_it_has_now(nele, again):  # noqa: F811
    other = JobModel(model=again["model"] or None, effort="high", access="somewhere-else", title="Opus")
    with nele.user.local("web-session"):
        JobJournal(nele.crud).save(nele.session, nele.job().model_copy(update={"runs_on": other}))
    assert runs(nele) == ("haiku", "low")
    saves(nele)  # other words alone carry nothing over
    assert runs(nele) == ("haiku", "low")
    saves(nele, **again)
    assert (nele.job().runs_on.access, runs(nele)) == ("claude-code", (again["model"] or "haiku", "high"))


def test_a_run_never_fails_for_it_and_says_so_once(tmp_path):
    house = House(tmp_path, config=FixtureConfig(fake_claude(tmp_path)))
    house.kernel.settings.state_dir.mkdir(exist_ok=True)
    house.job(runs_on=JobModel(model="osprey", effort="high", access="claude-code", title="Osprey 1"))
    house.due()
    with house.user.local("cli"):
        first = house.last()
        shown = house.messages()[-1][1]
    line = "Osprey 1 is not offered any more, so it runs on Sonnet, high."
    assert first.outcome == "done"
    assert first.report.startswith(line)
    assert line in shown
    house.due()
    with house.user.local("cli"):
        assert house.last().run_id != first.run_id
        assert "Osprey" not in house.last().report


def test_the_page_says_it_too_and_saving_other_words_keeps_the_choice(nele):  # noqa: F811
    gone = JobModel(model="osprey", access="claude-code", title="Osprey 1")
    with nele.user.local("web-session"):
        JobJournal(nele.crud).save(nele.session, nele.job().model_copy(update={"runs_on": gone}))
    assert "Osprey 1 is not offered any more" in nele("job-model", job_id=BRIEF.job_id).instead
    saves(nele, model="osprey")
    assert chosen(nele) == ("osprey", None)


def test_an_exact_model_of_the_heinzel_does_not_stop_its_job(nele):  # noqa: F811
    assert HeinzelIntelligence().model is None
    saves(nele, effort="low", model="")
    assert (chosen(nele), runs(nele)) == ((None, "low"), ("haiku", "low"))
