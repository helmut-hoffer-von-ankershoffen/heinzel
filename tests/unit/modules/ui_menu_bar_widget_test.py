"""A widget may ask for a section of the Mac's menu bar window: `menu_bar`, `today`, a title, a live list line."""

from datetime import timedelta

import pytest

from heinzel import ListEntry, ListWidget, MetricWidget, Module
from heinzel.modules.system.ui import UiService, render_widgets
from heinzel.spec._look_lets import WidgetLet

pytestmark = pytest.mark.unit


def clock() -> Module:
    module = Module("zones", "World clock.")

    @module.operation
    def times() -> int:
        """The times."""
        return 3

    @module.widget(source="times", name="zones", menu_bar="medium", today=False, refresh="5m", order=300)
    def zones(count: int) -> ListWidget:
        live = {"kind": "clock", "zone": "Asia/Singapore"}
        return ListWidget(
            title="World clock", items=[ListEntry.model_validate({"text": "Singapore", "live": live})] * count
        )

    @module.widget(source="times")
    def plain(count: int) -> MetricWidget:
        return MetricWidget(label="Plain metric", value=str(count))

    return module


def test_the_size_reaches_the_entry_with_a_title_and_the_widget_is_off_today(make_kernel) -> None:
    ui = make_kernel(builtins=True, zones=clock()).resolve(UiService)
    zones, plain = [e for e in ui.widgets() if e.module == "zones"]
    assert (zones.menu_bar, zones.title, zones.slots) == ("medium", "World clock", {"today": False})
    assert (plain.menu_bar, plain.title, plain.slots) == (None, "Plain", {"today": True})  # no title of its own
    assert isinstance(zones.widget, ListWidget)
    assert zones.widget.items[0].live is not None
    assert zones.widget.items[0].live.kind == "clock"


def test_a_wrong_size_is_refused() -> None:
    module = Module("bad", "Bad.")
    with pytest.raises(ValueError, match="menu_bar"):

        @module.widget(source="x", menu_bar="huge")  # type: ignore[arg-type]
        def view(result: object) -> None:
            return None

    let = WidgetLet(name="ok", source="x", view=lambda result: None, refresh=timedelta(minutes=5), menu_bar="wide")
    assert let.menu_bar == "wide"


def test_the_listing_shows_the_menu_bar_column(make_kernel) -> None:
    ui = make_kernel(builtins=True, zones=clock()).resolve(UiService)
    table = render_widgets([e for e in ui.widgets() if e.module == "zones"])
    assert [column.header for column in table.columns][-1] == "Menu bar"  # type: ignore[attr-defined]
    assert [str(cell) for cell in table.columns[-1].cells] == ["medium", "-"]  # type: ignore[attr-defined]
