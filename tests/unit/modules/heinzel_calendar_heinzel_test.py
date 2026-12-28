"""The Heinzel that keeps the owner's calendar: the chosen one, else the first created that can speak."""

from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_heinzel import ChosenCalendarHeinzel
from heinzel.modules.heinzel._session_models import HeinzelAppearance, SessionList, SessionSummary
from heinzel.services.core._heinzel_news import since

pytestmark = pytest.mark.unit

FIRST, SECOND, THIRD = (f"hz-01ARZ3NDEKTSV4RRFFQ69G5FA{c}" for c in "VWX")


def summary(session: str, name: str, state: str = "awake", hat: str | None = None) -> SessionSummary:
    return SessionSummary(
        session_id=session,
        name=name,
        state=state,
        last_seq=1,
        updated_at="2026-12-06T10:00:00Z",
        appearance=HeinzelAppearance(hat=hat),
    )


def rule(tmp_path, *rows: SessionSummary) -> ChosenCalendarHeinzel:
    kernel = SimpleNamespace(settings=SimpleNamespace(state_dir=str(tmp_path)))
    repository = SimpleNamespace(search_storage_id=str(tmp_path / "windows"))
    sessions = SimpleNamespace(listing=lambda: SessionList(sessions=list(rows)), repository=repository)
    return ChosenCalendarHeinzel(kernel, sessions)  # ty: ignore[invalid-argument-type]


def test_without_a_choice_the_first_created_that_can_speak_wins(tmp_path) -> None:
    found = rule(
        tmp_path,
        summary(THIRD, "Third"),
        summary(FIRST, "Retired one", "retired"),
        summary(SECOND, "Helmi", hat="purple"),
    ).speaker()
    assert found is not None
    assert (found.session, found.name, found.hat) == (SECOND, "Helmi", "purple")


def test_a_proposed_one_speaks_only_when_no_other_can_and_an_empty_roster_gives_none(tmp_path) -> None:
    alone = rule(tmp_path, summary(FIRST, "Idea", "proposed")).speaker()
    assert alone is not None
    assert alone.name == "Idea"
    mixed = rule(tmp_path, summary(FIRST, "Idea", "proposed"), summary(SECOND, "Two")).speaker()
    assert mixed is not None
    assert mixed.name == "Two"
    assert rule(tmp_path).speaker() is None
    assert rule(tmp_path, summary(FIRST, "Gone", "retired")).speaker() is None


def test_the_chosen_one_wins_until_it_is_retired_then_the_first_created_does(tmp_path) -> None:
    both = rule(tmp_path, summary(FIRST, "One"), summary(SECOND, "Two"))
    chosen = both.choose(SECOND)
    assert chosen is not None
    assert chosen.name == "Two"
    assert both.speaker() == chosen
    assert [(word.session, word.parts) for word in since(tmp_path / "windows", 0) or ()] == [(SECOND, ("calendar",))]
    gone = rule(tmp_path, summary(FIRST, "One"), summary(SECOND, "Two", "retired"))
    found = gone.speaker()
    assert found is not None
    assert found.name == "One"
    cleared = both.choose(None)
    assert cleared is not None
    assert cleared.name == "One"


def test_only_a_usable_heinzel_can_be_chosen(tmp_path) -> None:
    only = rule(tmp_path, summary(FIRST, "One"), summary(SECOND, "Two", "retired"))
    for bad in (SECOND, THIRD):
        with pytest.raises(HeinzelError):
            only.choose(bad)
