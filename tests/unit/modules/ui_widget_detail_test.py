"""A widget may name its detail page (`detail`): the card's Open button goes there; a view may name its own."""

from datetime import timedelta

import pytest

from heinzel import MetricWidget, Module, Navigate, WidgetView, WidgetViews
from heinzel.modules.system.ui import UiService
from heinzel.spec._look_lets import WidgetLet

pytestmark = pytest.mark.unit


def sample() -> Module:
    module = Module("sampled", "Sampled.")

    @module.operation
    def value() -> int:
        """The value."""
        return 42

    @module.widget(source="value", detail="/?panel=sampled:inspector")
    def opens(number: int) -> MetricWidget:
        return MetricWidget(label="Opens", value=str(number))

    @module.widget(source="value", name="views", detail=Navigate(path="/doctor"))
    def views(number: int) -> WidgetViews:
        first = WidgetView(id="one", label="One", widget=MetricWidget(label="One", value=str(number)))
        own = WidgetView(
            id="two",
            label="Two",
            widget=MetricWidget(label="Two", value=str(number)),
            detail=Navigate(path="/doctor/activity?show=compute"),
        )
        return WidgetViews(views=[first, own])

    @module.widget(source="value", name="closed")
    def closed(number: int) -> MetricWidget:
        return MetricWidget(label="Closed", value=str(number))

    return module


def test_the_detail_page_reaches_the_entry_and_a_view_keeps_its_own(make_kernel) -> None:
    ui = make_kernel(builtins=True, sampled=sample()).resolve(UiService)
    entries = {e.id: e for e in ui.widgets() if e.module == "sampled"}
    assert entries["sampled:opens"].detail == Navigate(path="/?panel=sampled:inspector")
    assert entries["sampled:closed"].detail is None
    card = entries["sampled:views"]
    assert card.detail == Navigate(path="/doctor")
    assert card.views is not None
    assert [view.detail for view in card.views] == [None, Navigate(path="/doctor/activity?show=compute")]


@pytest.mark.parametrize("bad", ["https://example.com", "doctor", "/../etc", "//evil", 3])
def test_a_detail_that_is_no_in_app_path_is_refused(bad: object) -> None:
    with pytest.raises(ValueError, match="detail is an in-app path"):
        WidgetLet(name="bad", source="x", view=lambda result: None, refresh=timedelta(minutes=5), detail=bad)  # type: ignore[arg-type]


def test_the_process_activity_card_opens_the_doctor_activity_page(make_kernel) -> None:
    ui = make_kernel(builtins=True).resolve(UiService)
    let = next(c.let for c in ui.contributions(WidgetLet) if c.id == "system.doctor:process-activity")
    assert isinstance(let, WidgetLet)
    assert let.detail == Navigate(path="/doctor/activity")
