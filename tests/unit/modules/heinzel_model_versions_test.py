"""Which version a job is held to, what is higher, and what is gone (ADR 0256)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel.ai._ai_models import ModelOffer, list_offers
from heinzel.modules.heinzel._model_names import remember
from heinzel.modules.heinzel._model_versions import (
    Version,
    another,
    claude_job_offers,
    claude_watched,
    gone,
    note_answer,
    note_gone,
    note_there,
    says_no_such_model,
    stands_in,
    sure_offers,
    version_of,
)
from heinzel.services.ai._models import MAX_OFFERS

pytestmark = pytest.mark.unit


def offers(*ids: str, **levels: str) -> list[ModelOffer]:
    marked = {model.replace("_", "-").replace("--", "."): level for model, level in levels.items()}
    return [
        ModelOffer(id=each, title=each, thinking="adaptive", efforts=["low", "high"], level=marked.get(each))
        for each in ids
    ]


@pytest.mark.parametrize(
    ("model", "family", "number"),
    [
        ("claude-opus-5-6-20261001", "opus", (5, 6)),
        ("claude-opus-5-6", "opus", (5, 6)),
        ("claude-opus-5", "opus", (5,)),
        ("claude-3-5-sonnet-20241022", "sonnet", (3, 5)),
        ("claude-3-5-sonnet-latest", "sonnet", (3, 5)),
        ("anthropic/claude-sonnet-4.5", "sonnet", (4, 5)),
        ("us.anthropic.claude-haiku-4-5-20251001-v1:0", "haiku", (4, 5)),
        ("claude-opus-4-1@20250805", "opus", (4, 1)),
        ("sonnet", "sonnet", ()),
        ("gpt-5.10-mini", "gpt-#-mini", (5, 10)),
        ("gpt-5.6-2026-08-07", "gpt-#", (5, 6)),
        ("gemini-3.0-pro", "gemini-#-pro", (3,)),
        ("mistral-large", "mistral-large", ()),
        ("gpt-4-0613", "gpt-#", (4,)),
        ("gpt-4-0125-preview", "gpt-#-preview", (4,)),
        ("gpt-3.5-turbo-1106", "gpt-#-turbo", (3, 5)),
        ("gemini-2.0-flash-001", "gemini-#-flash", (2,)),
        ("mistral-large-2411", "mistral-large-#", (2411,)),
    ],
)
def test_a_name_holds_a_family_and_numbers(model, family, number):
    assert version_of(model) == Version(family, number)


@pytest.mark.parametrize(
    ("was", "there", "now", "how"),
    [
        ("claude-sonnet-5-5", ["claude-sonnet-5-5", "claude-sonnet-5-6"], "claude-sonnet-5-5", "same"),
        ("claude-sonnet-5-5", ["claude-sonnet-5-10", "claude-sonnet-5-6"], "claude-sonnet-5-6", "higher"),
        ("claude-sonnet-5-6", ["claude-sonnet-5-5", "claude-sonnet-5-10"], "claude-sonnet-5-10", "higher"),
        ("claude-sonnet-5-6", ["claude-sonnet-6"], "claude-sonnet-6", "higher"),
        ("claude-sonnet-5-6-20261001", ["claude-sonnet-5-6-20261101"], "claude-sonnet-5-6-20261101", "same"),
        (
            "claude-sonnet-5-6",
            ["claude-sonnet-5-5", "claude-opus-5-6", "claude-opus-5-5"],
            "claude-opus-5-5",
            "stronger",
        ),
        ("claude-haiku-5-5", ["claude-fable-1", "claude-opus-5-5"], "claude-opus-5-5", "stronger"),
        ("claude-fable-5-1", ["claude-fable-5", "claude-opus-5-6", "claude-fable-4"], "claude-fable-5", "lower"),
        ("claude-fable-5-1", ["claude-opus-5-6", "claude-opus-5-10", "claude-haiku-5"], "claude-opus-5-10", "lower"),
        ("claude-sonnet-5-5", ["sonnet"], "sonnet", "higher"),
        ("gpt-5.6-mini", ["gpt-5.10-mini", "gpt-5.10", "gpt-5.5-mini"], "gpt-5.10-mini", "higher"),
        ("gpt-5.6-mini", ["gpt-5.5-mini", "gpt-5.10"], "gpt-5.5-mini", "lower"),
        ("gpt-4.1", ["gpt-4-0613", "gpt-5"], "gpt-5", "higher"),
        ("grok-4.1", ["grok-4-0709", "grok-5"], "grok-5", "higher"),
        ("gemini-2.0-flash-001", ["gemini-1.5-flash", "gemini-2.5-flash"], "gemini-2.5-flash", "higher"),
        ("mistral-large-2411", ["mistral-large-2407", "mistral-large-2512"], "mistral-large-2512", "higher"),
    ],
)
def test_the_next_higher_one_takes_over(was, there, now, how):
    found = stands_in(was, None, offers(*there))
    assert (found.offer.id, found.how) == (now, how)


def test_another_maker_goes_up_by_what_its_ai_marks():
    there = offers("gpt-6", "gpt-5.9", "gpt-5.5-mini", **{"gpt-6": "high", "gpt-5.5-mini": "medium"})
    found = stands_in("gpt-5.6-mini", "medium", there)
    assert (found.offer.id, found.how) == ("gpt-5.9", "stronger")
    found = stands_in("osprey-1", "medium", there)
    assert (found.offer.id, found.how) == ("gpt-5.5-mini", "unknown")
    assert stands_in("osprey-1", None, there) is None
    assert stands_in("osprey-1", None, there, "gpt-6").offer.id == "gpt-6"


def test_only_what_can_be_used_takes_over():
    broken, fine = offers("claude-sonnet-5-6", "claude-sonnet-5-7")
    broken = broken.model_copy(update={"available": False})
    assert stands_in("claude-sonnet-5-5", None, [broken, fine]).offer.id == "claude-sonnet-5-7"
    assert stands_in("claude-sonnet-5-6", None, [broken, fine]).offer is broken  # there, and only not answering now


def test_what_is_gone_is_kept_for_a_week_and_until_it_answers(tmp_path):
    note_gone(tmp_path / "state", "claude-code", "claude-sonnet-5-5")
    folder = tmp_path / "state"
    assert gone(folder, "claude-code") == {"claude-sonnet-5-5"}
    assert gone(folder, "another-way") == frozenset()
    assert gone(folder, "claude-code", datetime.now(UTC) + timedelta(days=8)) == frozenset()
    note_there(folder, "claude-code", "claude-sonnet-5-6")
    assert gone(folder, "claude-code") == {"claude-sonnet-5-5"}
    note_there(folder, "claude-code", "claude-sonnet-5-5")
    assert gone(folder, "claude-code") == frozenset()
    (folder / "models-gone.json").write_text("broken", encoding="utf-8")
    assert gone(folder, "claude-code") == frozenset()


@pytest.mark.parametrize(
    ("status", "body", "no_such"),
    [
        (404, {"error": {"code": "model_not_found"}}, True),
        (404, "The model gpt-5.6 does not exist", True),
        (404, "page not found", False),
        (429, "gpt-5.6 is busy", False),
        (503, "model_not_found", False),
        (401, "gpt-5.6", False),
        (None, None, False),
    ],
)
def test_only_the_answer_that_there_is_no_such_model_counts(status, body, no_such):
    assert says_no_such_model(status, body, "gpt-5.6") is no_such


@pytest.mark.parametrize(
    ("row", "marks"),
    [
        ({"type": "result", "is_error": True, "api_error_status": 404}, True),
        ({"type": "result", "is_error": True, "api_error_status": 529}, False),
        ({"type": "result", "is_error": True, "api_error_status": 429}, False),
        ({"type": "result", "is_error": True}, False),
        ({"type": "result", "is_error": False, "result": "404"}, False),
    ],
)
def test_the_bridge_to_claude_code_notes_a_model_that_is_gone(tmp_path, row, marks):
    said = SimpleNamespace(stdout='{"type": "system"}\n' + json.dumps(row) + "\n")
    execute = claude_watched(lambda: said, tmp_path, "claude-code", "claude-sonnet-5-5")
    assert execute() is said
    assert bool(gone(tmp_path, "claude-code")) is marks


def test_claude_code_offers_versions_as_far_as_they_are_known(tmp_path):
    remember(tmp_path, "claude-sonnet-5-6-20261001")
    there = {each.id: each.label for each in claude_job_offers(tmp_path, "claude-code")}
    assert there == {"fable": "Fable", "opus": "Opus", "claude-sonnet-5-6-20261001": "Sonnet 5.6", "haiku": "Haiku"}
    held = [each.id for each in claude_job_offers(tmp_path, "claude-code", "claude-sonnet-5-5")]
    assert held == ["fable", "opus", "claude-sonnet-5-6-20261001", "claude-sonnet-5-5", "haiku"]
    note_gone(tmp_path, "claude-code", "claude-sonnet-5-5")
    assert "claude-sonnet-5-5" not in [e.id for e in claude_job_offers(tmp_path, "claude-code", "claude-sonnet-5-5")]


def test_a_list_nobody_can_read_makes_nobody_guess(tmp_path):
    there = offers("gpt-5.6")
    with pytest.raises(HeinzelError, match="the job stays on GPT"):
        sure_offers(lambda: ([], "no answer"), tmp_path, "openai", "gpt-5.5", "GPT 5.5")
    with pytest.raises(HeinzelError, match="doesn't guess"):
        sure_offers(lambda: (there, "showing the last list"), tmp_path, "openai", "gpt-5.5", "GPT 5.5")
    assert sure_offers(lambda: (there, "showing the last list"), tmp_path, "openai", "gpt-5.6", "") == there
    assert sure_offers(lambda: (there, ""), tmp_path, "openai", "gpt-5.5", "") == there


@pytest.mark.parametrize(
    "rows",
    [
        [{"id": "gpt-5.6"}, {"id": "gpt-5.5", "level": "ultra"}],
        [{"id": "gpt-5.6"}, {"id": "gpt-5.5", "thinking": "adaptive", "efforts": ["low", "beyond"]}],
        [*({"id": f"gpt-6.{number}"} for number in range(MAX_OFFERS)), {"id": "gpt-5.5"}],
    ],
)
def test_a_model_that_only_does_not_show_is_not_gone(tmp_path, rows):
    """The words of the notes are those of the list itself, so a change of them fails here."""

    def read():
        return list_offers(SimpleNamespace(name="openai", adapter=plugin, unanswered=None, kept=None))

    class Plugin:
        def models(self):
            return rows

    plugin = Plugin()
    with pytest.raises(HeinzelError, match="the job stays on GPT"):
        sure_offers(read, tmp_path, "openai", "gpt-5.5", "GPT 5.5")
    there = str(rows[0]["id"])
    assert there in [each.id for each in sure_offers(read, tmp_path, "openai", there, "")]


@pytest.mark.parametrize(
    ("asked", "answered", "differs"),
    [
        ("claude-sonnet-5-5", "claude-sonnet-5-6", True),
        ("claude-sonnet-5-5", "claude-opus-5-5", True),
        ("claude-sonnet-5-5", "claude-sonnet-5-5-20261001", False),
        ("sonnet", "claude-sonnet-5-6", False),
        ("sonnet", "claude-opus-5-6", True),
        ("gpt-5.6-mini", "gpt-5.6-mini-2026-08-07", False),
        ("gpt-5.6-mini", "gpt-5.6", True),
        ("my-server-2", "gpt-5.6", False),
        ("claude-sonnet-5-5", "something", False),
        ("qwen3:8b", "qwen3", False),
        ("qwen3", "qwen3:8b", False),
        ("qwen3", "qwen3:latest", False),
        ("qwen3", "qwen4:8b", True),
        ("anthropic.claude-sonnet-5-5-v1:0", "claude-sonnet-5-5", False),
        ("qwen3:8b", "qwen3:14b", True),
        ("qwen3:8b", "qwen4", True),
    ],
)
def test_another_model_answered_only_where_the_names_tell(asked, answered, differs):
    assert another(asked, answered) is differs


def test_what_a_family_means_is_what_answered_to_its_name(tmp_path):
    note_answer(tmp_path, "claude-code", "claude-haiku-5-6", "claude-haiku-5-6")
    note_answer(tmp_path, "claude-code", "haiku", "claude-haiku-5-5")
    note_answer(tmp_path, "claude-code", "claude-haiku-5-4", "claude-haiku-5-4")
    there = [each for each in claude_job_offers(tmp_path, "claude-code") if version_of(each.id).family == "haiku"]
    assert [(each.id, each.aliases) for each in there] == [("claude-haiku-5-5", ["haiku"]), ("claude-haiku-5-6", [])]


@pytest.mark.parametrize("note", ["1 offers skipped: a level", "showing the last list"])
def test_a_model_that_is_gone_goes_up_only_in_its_family_while_the_list_is_not_whole(tmp_path, note):
    note_gone(tmp_path, "acme", "claude-opus-5-6")
    held = ("claude-opus-5-6", "Opus 5.6")
    higher = offers("claude-fable-5-1", "claude-opus-5-7")
    assert sure_offers(lambda: (higher, note), tmp_path, "acme", *held) == higher
    for there in (offers("claude-fable-5-1"), offers("claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5")):
        with pytest.raises(HeinzelError, match=r"Opus 5\.6 is gone, and hz can't read now all the models"):
            sure_offers(lambda there=there: (there, note), tmp_path, "acme", *held)
    whole = offers("claude-fable-5-1", "claude-opus-5-6")
    assert [each.id for each in sure_offers(lambda: (whole, ""), tmp_path, "acme", *held)] == ["claude-fable-5-1"]


def test_a_list_that_is_being_read_is_waited_for(tmp_path, monkeypatch):
    monkeypatch.setattr("heinzel.modules.heinzel._model_versions._WAIT", 0)
    lists = [([], "its model list is being read again; showing the last list"), (offers("gpt-5.6"), "")]
    assert [e.id for e in sure_offers(lambda: lists.pop(0), tmp_path, "openai", "gpt-5.5", "")] == ["gpt-5.6"]
