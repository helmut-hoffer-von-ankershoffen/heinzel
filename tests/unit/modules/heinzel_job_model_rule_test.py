"""How a word about the model or the effort of a job meets what it runs on now and a card that waits (ADR 0227).

The table of `_job_model_rule`, line by line: what the job has, what waits, what is said, and what comes out.
"""

import contextlib

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._model_names import RanOn
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._talk_model import claude_offers
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import BRIEF, helga  # noqa: F401
from tests.unit.modules.heinzel_job_model_test import chosen, runs, said, saves
from tests.unit.modules.heinzel_other_test import two  # noqa: F401
from tests.unit.modules.heinzel_talk_model_test import nele  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

# What the job has: a simple choice by its word, else a model and an effort; None: hz chooses, and takes Haiku.
OPUS, OPUS_MAX, FABLE_MEDIUM = ("opus", None), ("opus", "max"), ("fable", "medium")
LOW_ALONE = (None, "low")

# What waits on a card, by whether the person spoke of it: what they wrote, whether a stranger's words were there too.
ITS_SONNET = ("This one is too shallow.", False, {"model": "sonnet"})
ITS_OPUS = ("This one is too shallow.", False, {"model": "opus"})
ITS_HAIKU = ("What does that mail say?", True, {"model": "haiku", "effort": "low"})
ITS_HIGH = ("This one is too shallow.", False, {"effort": "high"})
THEIR_FABLE = ("Take Fable for this one", False, {"model": "fable"})
THEIR_FABLE_MAX = ("Take Fable for this one, at max effort", False, {"model": "fable", "effort": "max"})
THEIR_OPUS = ("Do this one with Opus.", True, {"model": "opus"})
THEIR_MAX = ("Use max effort for this job.", False, {"effort": "max"})

# What is said now, and what the Heinzel calls the tool with.
HIGH = ("Use high effort for this job.", {"effort": "high"})
MEDIUM = ("Use medium effort for this job.", {"effort": "medium"})
LOW = ("Use low effort for this job.", {"effort": "low"})
MAX = ("and max effort please", {"effort": "max"})
ITSELF_HIGH = ("Make it better", {"effort": "high"})
ITSELF_LOW = ("That is more than it needs.", {"effort": "low"})
ITSELF_OPUS = ("Make it better", {"model": "opus"})
USE_OPUS = ("No, use Opus instead", {"model": "opus"})
AND_OPUS = ("And do it with Opus, please", {"model": "opus"})
AND_FABLE = ("And do it with Fable, please", {"model": "fable"})
USE_FABLE = ("Yes, take Fable", {"model": "fable"})
OPUS_AT_HIGH = ("No, do this one with Opus, high effort", {"model": "opus", "effort": "high"})


def with_model(words, model):
    """The same words, and the Heinzel names a model beside them that the person has not named."""
    return words[0], {**words[1], "model": model}


def has(nele, now) -> None:  # noqa: F811
    if isinstance(now, str):
        nele.says("turn-page", thinking=now)
    elif now is not None:
        saves(nele, model=now[0] or "", effort=now[1])


def on_cards(nele) -> list[tuple[str | None, str | None]]:  # noqa: F811
    """The model and the effort on each card that waits."""
    wanted = [each.other.job.runs_on for each in nele("jobs").asks]
    return [(on.model, on.effort) for on in wanted]


def stands(nele):  # noqa: F811
    """What the job has: a simple choice by its word, else the model and the effort."""
    return nele.job().thinking or chosen(nele)


@pytest.mark.parametrize(
    ("now", "words", "then"),
    [
        (None, HIGH, (None, "high")),
        (None, ITSELF_LOW, (None, "low")),
        (LOW_ALONE, HIGH, (None, "high")),
        ("quick", HIGH, ("haiku", "high")),
        ("normal", HIGH, ("sonnet", "high")),
        ("thorough", HIGH, ("opus", "high")),
        ("thorough", with_model(HIGH, "haiku"), ("opus", "high")),
        ("thorough", LOW, ("opus", "low")),
        ("thorough", ITSELF_LOW, ("opus", "low")),
        ("thorough", ITSELF_HIGH, ("opus", "high")),  # what it thinks at already, so it costs no more
        (OPUS, HIGH, ("opus", "high")),
        (OPUS, with_model(HIGH, "opus"), ("opus", "high")),
        (OPUS, with_model(HIGH, "sonnet"), ("opus", "high")),
        (OPUS_MAX, HIGH, ("opus", "high")),
        (FABLE_MEDIUM, LOW, ("fable", "low")),
    ],
)
def test_an_effort_alone_changes_only_the_effort_of_what_the_job_runs_on_now(nele, now, words, then):  # noqa: F811
    has(nele, now)
    model, _ = runs(nele)
    said(nele, words[0], **words[1])
    assert (stands(nele), runs(nele), on_cards(nele)) == (then, (model, then[1]), [])


@pytest.mark.parametrize(
    ("now", "words", "card"),
    [
        (None, ITSELF_HIGH, (None, "high")),
        (None, MAX, (None, "max")),
        ("thorough", MAX, ("opus", "max")),
        ("normal", MAX, ("sonnet", "max")),
        (OPUS, MAX, ("opus", "max")),
        (FABLE_MEDIUM, HIGH, ("fable", "high")),
        (FABLE_MEDIUM, ITSELF_HIGH, ("fable", "high")),
    ],
)
def test_what_is_dearer_needs_a_press_and_keeps_the_model_too(nele, now, words, card):  # noqa: F811
    has(nele, now)
    before = stands(nele), runs(nele)
    said(nele, words[0], **words[1])
    assert ((stands(nele), runs(nele)), on_cards(nele)) == (before, [card])
    [ask] = nele("jobs").asks
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (chosen(nele), runs(nele)[0]) == (card, before[1][0])


@pytest.mark.parametrize("page", [OPUS, ("opus", "medium"), OPUS_MAX, ("fable", "xhigh"), "thorough"])
@pytest.mark.parametrize("words", [HIGH, with_model(HIGH, "opus"), with_model(HIGH, "sonnet")])
def test_a_model_the_heinzel_only_suggested_never_takes_the_place_of_the_chosen_one(nele, page, words):  # noqa: F811
    said(nele, ITS_SONNET[0], **ITS_SONNET[2])
    has(nele, page)
    model, _ = runs(nele)
    said(nele, words[0], **words[1])
    assert (chosen(nele), runs(nele)) == ((model, "high"), (model, "high"))
    assert on_cards(nele) == [("sonnet", None)]


# The card -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("card", "now", "words", "then", "cards"),
    [
        # The person names an effort alone, and it counts at once: only for what the job runs on now.
        (ITS_OPUS, None, HIGH, (None, "high"), [("opus", None)]),
        (ITS_OPUS, None, LOW, (None, "low"), [("opus", None)]),
        (ITS_HAIKU, OPUS_MAX, HIGH, ("opus", "high"), [("haiku", "low")]),
        (THEIR_FABLE, None, HIGH, (None, "high"), [("fable", "high")]),
        (THEIR_FABLE, OPUS_MAX, MEDIUM, ("opus", "medium"), [("fable", "medium")]),
        (THEIR_FABLE_MAX, OPUS, HIGH, ("opus", "high"), [("fable", "high")]),
        (THEIR_OPUS, None, HIGH, (None, "high"), [("opus", "high")]),
        (ITS_HIGH, None, MEDIUM, (None, "medium"), []),
        (ITS_HIGH, None, HIGH, (None, "high"), []),
        (THEIR_MAX, None, HIGH, (None, "high"), []),
        # The same, but it needs a press: their own model on a card gets it, a suggested one gives way.
        (THEIR_FABLE, None, MAX, None, [("fable", "max")]),
        (THEIR_FABLE, None, with_model(MAX, "fable"), None, [("fable", "max")]),
        (THEIR_OPUS, None, MAX, None, [("opus", "max")]),
        (ITS_OPUS, None, MAX, None, [(None, "max")]),
        (ITS_SONNET, OPUS, MAX, OPUS, [("opus", "max")]),
        (ITS_HIGH, None, MAX, None, [(None, "max")]),
        # It has that effort already: nothing changes for the job, and the card follows all the same.
        (THEIR_FABLE, ("opus", "high"), HIGH, ("opus", "high"), [("fable", "high")]),
        (THEIR_MAX, ("opus", "high"), HIGH, ("opus", "high"), []),
        (ITS_SONNET, ("opus", "high"), HIGH, ("opus", "high"), [("sonnet", None)]),
        (THEIR_FABLE, OPUS_MAX, MAX, OPUS_MAX, [("fable", "max")]),
        # Words hz can't read as a wish: what costs less counts, their card gets it, and none is taken away.
        (THEIR_FABLE, OPUS_MAX, ("Is low effort enough?", {"effort": "low"}), ("opus", "low"), [("fable", "low")]),
        (THEIR_FABLE, OPUS, ("What does Opus cost?", {"model": "opus"}), OPUS, [("fable", None)]),
        # The person names a model: that is their answer to the card.
        (THEIR_FABLE, None, USE_OPUS, OPUS, []),
        (THEIR_FABLE, OPUS, USE_OPUS, OPUS, []),
        (THEIR_FABLE, ("opus", "high"), USE_OPUS, ("opus", "high"), []),
        (THEIR_FABLE, "thorough", USE_OPUS, "thorough", []),
        (THEIR_FABLE, OPUS, OPUS_AT_HIGH, ("opus", "high"), []),
        (ITS_OPUS, None, OPUS_AT_HIGH, ("opus", "high"), []),
        (THEIR_FABLE_MAX, None, USE_FABLE, None, [("fable", "max")]),
        # They name a model alone, and their card is for an effort alone: it gets that model.
        (THEIR_MAX, None, AND_OPUS, OPUS, [("opus", "max")]),
        (THEIR_MAX, None, (AND_OPUS[0], {"model": "opus", "effort": "max"}), OPUS, [("opus", "max")]),
        (THEIR_MAX, None, AND_FABLE, None, [("fable", "max")]),
        (THEIR_MAX, "thorough", AND_OPUS, "thorough", [("opus", "max")]),
        (THEIR_MAX, OPUS, AND_FABLE, OPUS, [("fable", "max")]),
        (THEIR_MAX, None, OPUS_AT_HIGH, ("opus", "high"), []),
        (ITS_HIGH, None, AND_OPUS, OPUS, []),
        # The Heinzel by itself: what costs less counts, and nothing of its own takes the place of their card.
        (THEIR_FABLE, OPUS_MAX, ITSELF_LOW, ("opus", "low"), [("fable", None)]),
        (THEIR_MAX, ("opus", "high"), ITSELF_LOW, ("opus", "low"), [("opus", "max")]),
        (ITS_OPUS, None, ITSELF_HIGH, None, [(None, "high")]),
        (ITS_HIGH, None, ITSELF_OPUS, None, [("opus", None)]),
        (ITS_OPUS, None, ITSELF_LOW, (None, "low"), [("opus", None)]),
        (ITS_SONNET, OPUS, ITSELF_HIGH, OPUS, [("opus", "high")]),
        (ITS_HAIKU, OPUS_MAX, ITSELF_HIGH, ("opus", "high"), [("haiku", "low")]),
    ],
)
def test_what_becomes_of_the_job_and_of_the_card_that_waits(  # noqa: PLR0913, PLR0917 - one line of the table
    nele,  # noqa: F811
    card,
    now,
    words,
    then,
    cards,
):
    message, stranger, asked = card
    if card is THEIR_MAX:
        has(nele, now)
        said(nele, message, heard=stranger, **asked)
    else:
        said(nele, message, heard=stranger, **asked)
        has(nele, now)
    assert len(nele("jobs").asks) == 1
    try:
        said(nele, words[0], **words[1])
    except HeinzelError as exc:
        assert "so already" in str(exc)  # noqa: PT017 - only this refusal is a line of the table
    assert (stands(nele), on_cards(nele)) == (then, cards)


@pytest.mark.parametrize("card", [THEIR_FABLE, THEIR_FABLE_MAX, THEIR_OPUS, THEIR_MAX])
@pytest.mark.parametrize("words", [ITSELF_HIGH, ITSELF_OPUS, ("Make it better", {"model": "sonnet"})])
def test_nothing_the_heinzel_finds_by_itself_takes_the_place_of_the_persons_card(nele, card, words):  # noqa: F811
    said(nele, card[0], heard=card[1], **card[2])
    before = on_cards(nele)
    with pytest.raises(HeinzelError, match="still waits on a card"):
        said(nele, words[0], **words[1])
    assert (stands(nele), on_cards(nele)) == (None, before)


@pytest.mark.parametrize(("card", "ends"), [(ITS_OPUS, OPUS), (THEIR_FABLE, ("fable", "high"))])
def test_the_card_that_goes_on_waiting_can_still_be_pressed(nele, card, ends):  # noqa: F811
    said(nele, card[0], **card[2])
    said(nele, HIGH[0], **HIGH[1])
    [ask] = nele("jobs").asks
    assert (ask.was.runs_on.effort, stands(nele)) == ("high", (None, "high"))  # it shows how the job stands now
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert stands(nele) == ends


@pytest.mark.parametrize("words", [THEIR_MAX, ITS_HIGH])
@pytest.mark.parametrize("page", [OPUS, ("opus", "medium"), FABLE_MEDIUM, "normal", "thorough"])
def test_a_card_for_an_effort_alone_keeps_the_model_chosen_after_it(nele, words, page):  # noqa: F811
    said(nele, words[0], **words[2])
    [before] = nele("jobs").asks
    has(nele, page)
    model, effort = runs(nele)[0], words[2]["effort"]
    [ask] = nele("jobs").asks
    on = ask.other.job
    assert (on.thinking, on.runs_on.model, on.runs_on.effort) == (None, model, effort)  # the card names both
    with pytest.raises(HeinzelError, match="not the text you saw"):
        nele("answer-ask", ask_id=before.ask_id, digest=before.digest, yes=True)
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (stands(nele), runs(nele)) == ((model, effort), (model, effort))


def another_ai(monkeypatch) -> None:
    """The Heinzel answers from now on with another AI, which changes no record of any job."""
    offers = claude_offers(None)
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "other-key")
    monkeypatch.setattr("heinzel.modules.heinzel._job_choice.way_of", lambda *_a: ("other-key", "Another", offers))


def another_model_behind_the_choice(monkeypatch) -> None:
    """The model that does the work of the job's choice becomes another one, and no record of the job changes."""
    kept = JobChoices.kept
    monkeypatch.setattr(JobChoices, "kept", lambda self, job: "fable" if kept(self, job) == "opus" else kept(self, job))


@pytest.mark.parametrize("moves", [another_ai, another_model_behind_the_choice])
def test_a_card_seen_before_what_it_would_do_changed_can_not_be_pressed(nele, monkeypatch, moves):  # noqa: F811
    said(nele, THEIR_MAX[0], **THEIR_MAX[2])
    has(nele, OPUS)
    [seen] = nele("jobs").asks
    job = nele.job()
    moves(monkeypatch)
    [ask] = nele("jobs").asks
    assert ask.other.job.runs_on != seen.other.job.runs_on
    with pytest.raises(HeinzelError, match="not the text you saw"):
        nele("answer-ask", ask_id=seen.ask_id, digest=seen.digest, yes=True)
    assert (nele.job(), len(nele("jobs").asks)) == (job, 1)
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (nele.job().runs_on, nele("jobs").asks) == (ask.other.job.runs_on, [])


@pytest.mark.parametrize(
    ("now", "words"),
    [(None, THEIR_MAX), (LOW_ALONE, THEIR_MAX), (OPUS, THEIR_MAX), (None, THEIR_FABLE_MAX)],
    ids=["no-choice", "an-effort", "a-model", "fable-max"],
)
def test_a_card_written_for_another_ai_says_so_and_can_not_be_pressed(nele, monkeypatch, now, words):  # noqa: F811
    with monkeypatch.context() as before:
        another_ai(before)
        has(nele, now)
        said(nele, words[0], **words[2])
        [seen] = nele("jobs").asks
        assert seen.problem is None
    job = nele.job()
    [ask] = nele("jobs").asks
    assert ask.problem == "This was asked for another AI than this Heinzel has now. So nothing would change."
    for view in (seen, ask):
        with pytest.raises(HeinzelError, match="for another AI than this Heinzel has now"):
            nele("answer-ask", ask_id=view.ask_id, digest=view.digest, yes=True)
    assert (nele.job(), len(nele("jobs").asks)) == (job, 1)


def test_a_card_says_why_where_no_heinzel_can_work_on_the_ai_now(nele, monkeypatch):  # noqa: F811
    said(nele, THEIR_FABLE_MAX[0], **THEIR_FABLE_MAX[2])

    def none_now(_self, _session):
        msg = "Heinzels can't work through this AI."
        raise HeinzelError(msg)

    monkeypatch.setattr(UserChatService, "access_of", none_now)
    [ask] = nele("jobs").asks
    assert ask.problem == "Heinzels can't work through this AI. So nothing would change."


def test_a_card_for_an_effort_that_the_model_chosen_after_it_refuses_says_so(nele, monkeypatch):  # noqa: F811
    said(nele, THEIR_MAX[0], **THEIR_MAX[2])
    has(nele, OPUS)

    def refuses(offer, effort):
        msg = f"{offer.label} doesn't think at “{effort}”. It takes Low."
        raise HeinzelError(msg)

    monkeypatch.setattr("heinzel.modules.heinzel._job_choice.takes", refuses)
    [ask] = nele("jobs").asks
    assert "doesn't think at “max”. It takes Low. So nothing would change." in ask.problem
    with pytest.raises(HeinzelError, match="nothing would change"):
        nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert (chosen(nele), len(nele("jobs").asks)) == (OPUS, 1)


def test_a_card_for_an_effort_stays_the_persons_once_the_job_has_another_model(nele):  # noqa: F811
    said(nele, THEIR_MAX[0], **THEIR_MAX[2])
    has(nele, OPUS)
    with pytest.raises(HeinzelError, match=r"Opus \(version not known yet\), max still waits on a card"):
        said(nele, ITSELF_HIGH[0], **ITSELF_HIGH[1])
    assert (stands(nele), on_cards(nele)) == (OPUS, [("opus", "max")])


def test_a_card_in_another_chat_keeps_the_model_named_in_its_own(two, monkeypatch):  # noqa: F811
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "claude-code")
    monkeypatch.setattr(UserChatService, "access_problem", lambda _self, _session=None: None)
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda _self, *_a, **_k: None)
    anton = two.of(two.anton)
    said(two.helga, "Anton should use max effort for this job", name="Anton", effort="max")
    said(anton, "Do this one with Opus, high effort", model="opus", effort="high")
    [ask] = two.helga("jobs").asks
    assert (ask.was.runs_on.effort, ask.other.job.runs_on.model) == ("high", "opus")
    two.press()
    assert (chosen(anton), runs(anton)) == (("opus", "max"), ("opus", "max"))


def test_a_card_that_can_not_follow_hides_no_change_that_counts(nele, monkeypatch):  # noqa: F811
    said(nele, THEIR_FABLE[0], **THEIR_FABLE[2])

    def refuses(*_a, **_k):
        msg = "Too many wait"
        raise HeinzelError(msg)

    monkeypatch.setattr(Others, "propose", refuses)
    heard, line = said(nele, HIGH[0], **HIGH[1])
    assert (stands(nele), line) == ((None, "high"), f"“{BRIEF.title}” runs on Haiku (version not known yet), high now.")
    assert "The card that waits stays as it was: Too many wait." in heard


@pytest.mark.parametrize(("effort", "cards"), [("high", [(None, "high")]), ("low", [])])
def test_more_effort_where_hz_itself_runs_the_dearest_needs_a_press_too(nele, monkeypatch, effort, cards):  # noqa: F811
    def fable(_self, job):
        thinks = job.runs_on.effort if job.runs_on is not None else "medium"
        return RanOn(model="fable", title="Fable", effort=thinks, effort_title=thinks.title())

    monkeypatch.setattr(JobChoices, "runs", fable)
    said(nele, f"Use {effort} effort for this job.", effort=effort)
    assert (chosen(nele), on_cards(nele)) == (None if cards else (None, effort), cards)


def test_a_card_for_another_ai_is_left_as_it_is(nele):  # noqa: F811
    other = JobModel(model="opus", access="somewhere-else", title="Opus")
    and_on_the_card(nele, {"runs_on": other, "thinking": None})
    said(nele, HIGH[0], **HIGH[1])
    assert (stands(nele), on_cards(nele)) == ((None, "high"), [OPUS])


def test_after_a_strangers_words_an_effort_joins_their_card_and_nothing_counts(nele):  # noqa: F811
    said(nele, THEIR_OPUS[0], heard=True, **THEIR_OPUS[2])
    said(nele, HIGH[0], heard=True, **HIGH[1])
    [ask] = nele("jobs").asks
    assert (stands(nele), on_cards(nele), ask.after_reading) == (None, [("opus", "high")], True)


@pytest.mark.parametrize(
    ("words", "cards"), [(HIGH, [("fable", "high")]), (USE_OPUS, []), (ITSELF_HIGH, [("fable", None)])]
)
def test_their_card_follows_after_a_strangers_words_too_where_the_job_has_it_already(nele, words, cards):  # noqa: F811
    said(nele, THEIR_FABLE[0], **THEIR_FABLE[2])
    has(nele, ("opus", "high"))
    with contextlib.suppress(HeinzelError):
        said(nele, words[0], heard=True, **words[1])
    assert (stands(nele), on_cards(nele)) == (("opus", "high"), cards)


def test_a_suggestion_the_person_then_names_is_theirs(nele):  # noqa: F811
    said(nele, ITS_OPUS[0], **ITS_OPUS[2])
    said(nele, USE_OPUS[0], heard=True, **USE_OPUS[1])
    said(nele, MAX[0], **MAX[1])
    assert (stands(nele), on_cards(nele)) == (None, [("opus", "max")])


def test_a_model_they_said_no_to_is_a_suggestion_when_it_comes_again(nele):  # noqa: F811
    said(nele, THEIR_OPUS[0], heard=True, **THEIR_OPUS[2])
    [ask] = nele("jobs").asks
    nele("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=False)
    said(nele, ITS_OPUS[0], **ITS_OPUS[2])
    said(nele, MAX[0], **MAX[1])
    assert (stands(nele), on_cards(nele)) == (None, [(None, "max")])


def test_what_the_model_hears_says_what_counts_and_what_waits(nele):  # noqa: F811
    said(nele, THEIR_FABLE[0], **THEIR_FABLE[2])
    heard, line = said(nele, HIGH[0], **HIGH[1])
    assert (line, "counts at once" in heard) == (
        f"“{BRIEF.title}” runs on Haiku (version not known yet), high now.",
        True,
    )
    assert "The card for Fable (version not known yet), high still waits for a press" in heard
    heard, line = said(nele, "Take Fable at high effort", model="fable", effort="high")
    assert "stands on a card" in heard
    has(nele, OPUS)
    heard, line = said(nele, USE_OPUS[0], **USE_OPUS[1])
    assert "That is so already: it runs on Opus (version not known yet), and nothing changes there" in heard
    assert "The card for Fable (version not known yet), high is gone, for this answers it" in heard
    assert (line, on_cards(nele)) == ("", [])


def test_a_simple_choice_is_named_with_its_model_once_only_the_effort_changes(nele):  # noqa: F811
    has(nele, "thorough")
    assert said(nele, HIGH[0], **HIGH[1])[1] == f"“{BRIEF.title}” runs on Opus (version not known yet), high now."


def test_the_effort_goes_with_what_runs_in_the_place_of_a_model_that_is_gone(nele):  # noqa: F811
    gone = JobModel(model="osprey", access="claude-code", title="Osprey 1")
    with nele.user.local("web-session"):
        JobJournal(nele.crud).save(nele.session, nele.job().model_copy(update={"runs_on": gone}))
    model, _ = runs(nele)
    said(nele, HIGH[0], **HIGH[1])
    assert (chosen(nele), runs(nele)) == ((model, "high"), (model, "high"))


# What else stands on the card -----------------------------------------------------------------------------------------


def and_on_the_card(nele, fields, state=None) -> None:  # noqa: F811
    with nele.user.local("cli"):
        others = Others(JobJournal(nele.crud), nele.session)
        others.propose("", nele.job().job_id, fields, None, state, after_reading=False, itself=True)


@pytest.mark.parametrize(
    ("words", "card"),
    [(MAX, ("fable", "max")), (HIGH, ("fable", "high")), (USE_OPUS, OPUS)],
)
def test_other_words_on_the_card_go_on_waiting(nele, words, card):  # noqa: F811
    said(nele, THEIR_FABLE[0], **THEIR_FABLE[2])
    and_on_the_card(nele, {"title": "Early brief"})
    said(nele, words[0], **words[1])
    [ask] = nele("jobs").asks
    assert (ask.other.job.title, on_cards(nele)) == ("Early brief", [card])


@pytest.mark.parametrize("now", [None, OPUS])
def test_a_pause_on_the_card_goes_on_waiting_without_the_model(nele, now):  # noqa: F811
    said(nele, THEIR_FABLE[0], **THEIR_FABLE[2])
    has(nele, now)
    and_on_the_card(nele, {"runs_on": nele("jobs").asks[0].other.job.runs_on, "thinking": None}, "pause")
    said(nele, USE_OPUS[0], **USE_OPUS[1])
    [ask] = nele("jobs").asks
    assert (stands(nele), ask.other.job, ask.other.state) == (OPUS, None, "pause")


def test_a_card_of_one_of_two_with_the_same_name_is_taken_back(two, monkeypatch):  # noqa: F811
    monkeypatch.setattr(UserChatService, "access_of", lambda _self, _session: "claude-code")
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda _self, *_a, **_k: None)
    namesake = two.make(
        "Anton", HeinzelJob(job_id="job-tea", title="Tea", task="Say it.", when=JobWhen(times=["15:00"]))
    )
    whose = {"name": "Anton", "job": "The time"}
    said(two.helga, "Anton should do the time with Fable", model="fable", **whose)
    two.says("Anton", job="The time", title="The hour")
    heard, _ = said(two.helga, "No, Anton should do the time with Opus", model="opus", **whose)
    [ask] = two.helga("jobs").asks
    assert "counts at once" in heard
    assert two.of(two.anton).job().runs_on.model == "opus"
    assert two.of(namesake).job().runs_on is None
    assert (ask.other.job.title, ask.other.job.runs_on.model) == ("The hour", "opus")


# With the operation behind the page -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("simple", "model"), [("quick", "haiku"), ("normal", "sonnet"), ("thorough", "opus")])
def test_an_effort_alone_keeps_the_model_of_a_simple_choice_with_save_job_too(nele, simple, model):  # noqa: F811
    has(nele, simple)
    view = nele("job-model", job_id=nele.job().job_id, effort="high")
    assert (view.would.model, view.would.effort) == (model, "high")
    job = nele.job()
    words = {name: getattr(job, name) for name in ("job_id", "title", "task", "tell", "today")}
    nele("save-job", **words, at=job.when.times, effort="high")
    assert (stands(nele), runs(nele)) == ((model, "high"), (model, "high"))


@pytest.mark.parametrize("effort", ["low", "high"])
def test_a_simple_choice_saved_with_an_effort_takes_the_place_of_a_named_model(nele, effort):  # noqa: F811
    has(nele, ("opus", "high"))
    job = nele.job()
    words = {name: getattr(job, name) for name in ("job_id", "title", "task", "tell", "today")}
    nele("save-job", **words, at=job.when.times, thinking="quick", effort=effort)
    assert stands(nele) == ("haiku", effort)


def test_the_model_it_runs_on_already_keeps_an_effort_that_was_chosen_alone(nele):  # noqa: F811
    has(nele, (None, "high"))
    said(nele, "Do this one with Haiku", model="haiku")
    assert (stands(nele), runs(nele)) == (("haiku", "high"), ("haiku", "high"))


def test_a_new_job_can_have_a_simple_choice_and_an_effort(nele):  # noqa: F811
    nele("save-job", title="Good night", task="Say good night.", at=["23:55"], thinking="thorough", effort="high")
    [new] = [view.job for view in nele("jobs").jobs if view.job.title == "Good night"]
    assert (new.thinking, new.runs_on.model, new.runs_on.effort) == (None, "opus", "high")
