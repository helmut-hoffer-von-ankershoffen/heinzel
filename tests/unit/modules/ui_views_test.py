"""A Today card with several views: the wire entry, the remembered choice and the shapes it shows them with."""

import pytest
from pydantic import ValidationError
from rich.console import Console

from heinzel import (
    CardWidget,
    ChartPoint,
    ChartStrip,
    ChartWidget,
    GraphicRow,
    HeinzelError,
    Module,
    Navigate,
    RunOperation,
    Sparkline,
    WidgetAction,
    WidgetView,
    WidgetViews,
)
from heinzel.kernel import user_config_dir
from heinzel.modules.system.ui import UiService, render_widgets

pytestmark = pytest.mark.unit


def _view(name: str, title: str = "t") -> WidgetView:
    return WidgetView(id=name, label=name.title(), widget=CardWidget(title=title))


def test_views_need_distinct_ids_and_at_most_six():
    with pytest.raises(ValidationError, match="distinct `id`"):
        WidgetViews(views=[_view("now"), _view("now")])
    with pytest.raises(ValidationError, match="at most 6"):
        WidgetViews(views=[_view(f"v{n}") for n in range(7)])
    with pytest.raises(ValidationError, match="at least 1"):
        WidgetViews(views=[])
    with pytest.raises(ValidationError, match="pattern"):
        _view("Not a name")


def _points(*values: float | None) -> list[ChartPoint]:
    return [ChartPoint(at=f"12:0{n}", value=value) for n, value in enumerate(values)]


def test_a_chart_takes_gaps_and_heat_strips():
    chart = ChartWidget(
        title="Cores",
        summary="2 cores, busiest 93 %",
        series=_points(1, None, 3),
        strips=[ChartStrip(label="Core 1", values=[0, None, 0.93])],
    )
    assert chart.series[1].value is None
    assert chart.strips is not None


@pytest.mark.parametrize(
    ("message", "values", "strips"),
    [
        ("a value in at least one point", (None, None), None),
        ("one value per point", (1, 2), [{"label": "a", "values": [0.1]}]),
        ("distinct `label`", (1, 2), [{"label": "a", "values": [0, 0]}] * 2),
        ("less than or equal to 1", (1, 2), [{"label": "a", "values": [0, 2]}]),
        ("at most 64", (1, 2), [{"label": f"c{n}", "values": [0, 0]} for n in range(65)]),
    ],
)
def test_a_chart_refuses_strips_it_cannot_draw(message, values, strips):
    with pytest.raises(ValidationError, match=message):
        ChartWidget.model_validate(
            {"title": "t", "summary": "s", "series": [p.model_dump() for p in _points(*values)], "strips": strips}
        )


def test_a_sparkline_needs_words_and_finite_values():
    row = GraphicRow(label="CPU", value="40%", spark=Sparkline(summary="now 40 %", values=[12, None, 40]))
    assert row.spark is not None
    with pytest.raises(ValidationError, match="summary"):
        Sparkline.model_validate({"values": [1]})
    with pytest.raises(ValidationError, match="finite"):
        Sparkline(summary="s", values=[float("inf")])


def machine() -> Module:
    """A module with a card of several views, one with a button, and a card that was renamed."""
    module = Module("acme", "Acme.")

    @module.operation
    def report() -> int:
        """Count."""
        return 3

    @module.widget(source="report", replaces=("old",))
    def machine(count: int) -> WidgetViews:
        action = WidgetAction(label="Again", effect=RunOperation(operation="report"))
        return WidgetViews(
            views=[
                WidgetView(id="now", label="Now", widget=CardWidget(title=f"{count} now", actions=[action])),
                WidgetView(id="later", label="Later", widget=CardWidget(title="later", actions=[action])),
            ]
        )

    @module.widget(source="report")
    def plain(_: int) -> CardWidget:
        return CardWidget(title="plain", actions=[WidgetAction(label="Go", effect=Navigate(path="/"))])

    return module


@pytest.fixture
def service(make_kernel) -> UiService:
    return make_kernel(builtins=True, acme=machine()).resolve(UiService)


def test_the_entry_keeps_widget_as_the_first_view_and_resolves_every_view(service):
    (entry,) = service.widgets("acme:machine")
    assert entry.problem is None
    assert entry.views is not None
    assert [view.id for view in entry.views] == ["now", "later"]
    assert entry.widget == entry.views[0].widget
    assert entry.selected is None
    for view in entry.views:
        assert isinstance(view.widget, CardWidget)
        effect = view.widget.actions[0].effect
        assert isinstance(effect, RunOperation)
        assert effect.call is not None


def test_a_plain_widget_has_no_views(service):
    (entry,) = service.widgets("acme:plain")
    assert isinstance(entry.widget, CardWidget)
    assert (entry.widget.title, entry.views, entry.selected) == ("plain", None, None)


def test_the_terminal_names_the_views(service):
    console = Console(width=200, record=True)
    console.print(render_widgets(service.widgets("acme:machine")))
    assert "[views: Now, Later]" in console.export_text()


def test_the_chosen_view_is_kept_beside_the_shown_choices(service):
    service.show("acme:plain", "today", shown=False)
    service.select("acme:old", "later")  # a retired id names the card that took over
    assert service.widgets("acme:machine")[0].selected == "later"
    text = (user_config_dir() / "config.toml").read_text(encoding="utf-8")
    assert "views" in text
    assert service.chosen() == {"acme:plain": {"today": False}}
    service.select("acme:machine", "later")  # no change, no write
    assert (user_config_dir() / "config.toml").read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    ("item", "view", "message"), [("acme:nope", "now", "No widget"), ("acme:machine", "A b", "view")]
)
def test_a_choice_that_names_nothing_is_refused(service, item, view, message):
    with pytest.raises(HeinzelError, match=message):
        service.select(item, view)


def test_a_broken_choice_table_is_left_alone(service):
    path = user_config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[system.ui]\nviews = "all"\n', encoding="utf-8")
    assert service.widgets("acme:machine")[0].selected is None
    with pytest.raises(HeinzelError, match="isn't valid"):
        service.select("acme:machine", "now")
    assert 'views = "all"' in path.read_text(encoding="utf-8")
