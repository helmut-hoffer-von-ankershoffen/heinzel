"""Where a number comes from (`About`): one field on everything a module shows, for the app, the CLI and agents."""

import inspect
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from heinzel import (
    About,
    CardWidget,
    ChartPoint,
    ChartWidget,
    GraphicWidget,
    ListWidget,
    MetricWidget,
    Module,
    ProgressWidget,
    StatusItem,
    TextWidget,
    WidgetView,
    WidgetViews,
)
from heinzel.kernel import Widget
from heinzel.modules.system.ui import UiService, render_status, render_widgets
from heinzel.testing.heads import operate

pytestmark = pytest.mark.unit

READ = datetime(2026, 3, 5, 9, 30, tzinfo=UTC)
SHOP = About(
    where="The shop's own order list, read through its API.",
    what="Every paid order since midnight, refunds left out.",
    how="The sum of the orders, each at the rate of its day.",
    missing="Orders of the last ten minutes may not be there yet.",
    read_at=READ,
)
KINDS: dict[str, Widget] = {
    "card": CardWidget(title="Orders", about=SHOP),
    "text": TextWidget(title="Orders", text="Twelve orders.", about=SHOP),
    "list": ListWidget(title="Orders", items=[], about=SHOP),
    "metric": MetricWidget(label="Orders", value="12", about=SHOP),
    "progress": ProgressWidget(label="Orders", done=1, total=2, about=SHOP),
    "graphic": GraphicWidget(label="Orders", value="12", about=SHOP),
    "chart": ChartWidget(
        title="Orders",
        summary="Rises to 12",
        series=[ChartPoint(at="a", value=1), ChartPoint(at="b", value=12)],
        about=SHOP,
    ),
}


def shop(widget: Widget | WidgetViews | None = None, item: StatusItem | None = None) -> Module:
    """A module that shows `widget` on Today and `item` in the footer."""
    module = Module("shop", "A made-up shop.")

    @module.operation
    def orders() -> int:
        """Count the orders."""
        return 12

    @module.widget(source="orders", name="orders")
    def on_today(_result: int) -> Widget | WidgetViews | None:
        return widget

    @module.status(source="orders", name="orders")
    def in_footer(_result: int) -> StatusItem | None:
        return item

    return module


def said(rendered: object, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """What the terminal prints, each line without the table's padding."""
    from rich.console import Console

    Console(width=200, no_color=True).print(rendered)
    return [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]


def test_every_kind_of_widget_is_tried_here():
    from typing import get_args

    union = get_args(get_args(Widget)[0]) or get_args(Widget)
    assert {each.model_fields["kind"].default for each in union} == set(KINDS)


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_carries_it_to_the_app_and_says_it_in_the_terminal(kind, make_kernel, capsys):
    service = make_kernel(builtins=True, shop=shop(KINDS[kind])).resolve(UiService)
    [entry] = service.widgets("shop:orders")
    assert entry.problem is None
    assert entry.widget is not None
    assert entry.widget.about == SHOP
    if kind == "text":  # the card that stands for a text says it too, for an app that doesn't know the text
        assert isinstance(entry.widget, CardWidget)
        assert entry.widget.whole is not None
        assert entry.widget.whole.about == SHOP
    lines = said(render_widgets([entry]), capsys)
    first = next(at for at, line in enumerate(lines) if line.startswith("Where from: "))
    assert lines[first:] == [
        "Where from: The shop's own order list, read through its API.",
        "What is counted: Every paid order since midnight, refunds left out.",
        "How it was worked out: The sum of the orders, each at the rate of its day.",
        "What is missing: Orders of the last ten minutes may not be there yet.",
        f"Last read: {READ.astimezone():%Y-%m-%d %H:%M}",
    ]


def test_a_pane_carries_it_too(make_kernel, capsys):
    item = StatusItem(text="12 orders", about=About(what="Every paid order since midnight."))
    service = make_kernel(builtins=True, shop=shop(item=item)).resolve(UiService)
    [entry] = service.status("shop:orders")
    assert entry.item is not None
    assert entry.item.about == About(what="Every paid order since midnight.")
    assert "What is counted: Every paid order since midnight." in said(render_status([entry]), capsys)


def test_each_view_of_a_card_says_its_own(make_kernel, capsys):
    views = WidgetViews(
        views=[
            WidgetView(id="today", label="Today", widget=MetricWidget(label="Orders", value="12", about=SHOP)),
            WidgetView(id="plain", label="Plain", widget=MetricWidget(label="Names", value="3")),
            WidgetView(
                id="week",
                label="This week",
                widget=MetricWidget(label="Orders", value="80", about=About(what="Every paid order since Monday.")),
            ),
        ]
    )
    service = make_kernel(builtins=True, shop=shop(views)).resolve(UiService)
    lines = said(render_widgets(service.widgets("shop:orders")), capsys)
    assert lines.index("Today") < lines.index("This week")
    assert "Plain" not in lines
    assert lines[lines.index("This week") + 1] == "What is counted: Every paid order since Monday."


def test_the_terminal_and_the_app_use_the_same_words():
    from pathlib import Path

    catalogue = (Path(__file__).parents[3] / "web/src/messages/plugins.ts").read_text(encoding="utf-8")
    for line in SHOP.lines():
        assert f': "{line.partition(": ")[0]}"' in catalogue


def test_nothing_marked_changes_nothing(make_kernel, capsys):
    service = make_kernel(builtins=True, shop=shop(MetricWidget(label="Orders", value="12"))).resolve(UiService)
    [entry] = service.widgets("shop:orders")
    assert entry.widget is not None
    assert entry.widget.about is None
    assert len(said(render_widgets([entry]), capsys)) == 2  # the head of the table and the one line


def test_an_agent_and_the_app_read_it_from_the_same_answer(make_kernel):
    kernel = make_kernel(builtins=True, shop=shop(KINDS["metric"]))
    for head in ("mcp", "web"):
        payload = operate(head, kernel, "system.ui.widgets", item="shop:orders").payload
        found = payload if isinstance(payload, list) else json.loads(json.dumps(payload))["result"]
        assert found[0]["widget"]["about"]["where"] == "The shop's own order list, read through its API."


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({}, "at least one of"),
        ({"where": None}, "at least one of"),
        ({"where": ""}, "at least 1 item"),
        ({"where": " \u200b "}, "at least 1 item"),
        ({"what": "x" * 101}, "at most 100 items"),
        ({"read_at": datetime(2026, 3, 5, 9, 30)}, "timezone"),  # noqa: DTZ001 - the moment without a zone is the case
        ({"source": "the shop"}, "Extra inputs"),
        ({"where": ["a", "b"]}, "valid string"),
    ],
)
def test_it_refuses_nothing_too_much_and_other_names(fields, why):
    with pytest.raises(ValidationError, match=why):
        About.model_validate(fields)


def test_a_line_is_one_line_of_plain_text():
    assert About(where="The shop's\n own \u202elist").where == "The shop's own list"
    assert About(read_at=READ).read_at == READ


def test_a_page_or_panel_declares_it(make_kernel, tmp_path):
    module = shop()
    page = module.view(tmp_path, name="orders", source="orders", title="Orders", fallback="Run hz.", abi=1, about=SHOP)
    module.view(tmp_path, name="plain", source="orders", title="Plain", fallback="Run hz.", abi=1)
    assert page.about == SHOP
    views = {view.id: view.about for view in make_kernel(builtins=True, shop=module).resolve(UiService).views()}
    assert views == {"shop:orders": SHOP, "shop:plain": None}
    with pytest.raises(ValueError, match="A view's about is an `About`"):
        module.view(tmp_path, name="odd", source="orders", title="Odd", fallback="Run hz.", abi=1, about="the shop")


@pytest.mark.parametrize("slot", ["sidebar", "settings", "background"])
def test_only_a_page_or_panel_has_a_title_to_say_it_beside(slot, tmp_path):
    with pytest.raises(ValueError, match="Only a page or panel takes `about`"):
        shop().view(
            tmp_path, name="odd", source="orders", title="Odd", fallback="Run hz.", abi=1, slot=slot, about=SHOP
        )


def test_a_plugin_can_ask_whether_this_hz_knows_it():
    """What the plugin guide tells an author to ask, so that one plugin runs on an older hz and on this one."""
    import heinzel

    assert getattr(heinzel, "About", None) is About
    assert "about" in inspect.signature(Module.view).parameters
    assert all("about" in type(widget).model_fields for widget in KINDS.values())


def test_a_whole_text_of_an_older_hz_has_none_and_breaks_nothing():
    """An hz that updates itself draws with the shapes it started with: they know no `about`, and nothing may break."""
    from heinzel.modules.system.ui import _texts

    class Older(TextWidget):
        about: None = None

    card = _texts.for_every_app(Older(title="Orders", text="Twelve orders."))
    assert isinstance(card, CardWidget)
    assert card.about is None
