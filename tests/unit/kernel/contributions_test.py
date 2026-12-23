"""Contributions are data the kernel checks (ADR 0056): links, texts, shapes, effects, slots and caps per module."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from heinzel import (
    ActionLet,
    CardWidget,
    ChartWidget,
    DetailLine,
    ListEntry,
    ListWidget,
    LiveClock,
    LiveUntil,
    MetricWidget,
    Module,
    Navigate,
    OpenUrl,
    ProgressWidget,
    RunCommand,
    RunOperation,
    StatusItem,
    StatusLet,
    WidgetAction,
    WidgetLet,
)
from heinzel.kernel import Badge, ChartPoint, ChartRange, Widget, link_problem
from heinzel.spec._contributions import ShareBar, ShareSegment

pytestmark = pytest.mark.unit


def view(result: object) -> None:
    """A view that shows nothing."""


@pytest.mark.parametrize(
    "link",
    [
        "/",
        "/doctor",
        "/contracts/weekly-report",
        "/?settings=clock",
        "https://acme.example/pulls",
        "https://acme.example:8443/a?b=c#d",
        "https://meet.acme.example/j/123?pwd=x",
    ],
)
def test_https_links_and_in_app_paths_pass(link):
    assert link_problem(link) is None


@pytest.mark.parametrize(
    ("link", "why"),
    [
        ("//evil.example", "in-app path"),
        ("/\\evil.example", "in-app path"),
        ("/a/../b", "in-app path"),
        ("/a//b", "in-app path"),
        ("/Doctor", "in-app path"),
        ("/a?x=1&y=2", "in-app path"),
        ("/a\n", "in-app path"),
        ("http://acme.example", "https"),
        ("javascript:alert(1)", "https"),
        ("https://user:secret@acme.example/", "user information"),
        ("https://token@acme.example/", "user information"),
        ("https://acme.example/a b", "spaces"),
        ("https://acme.example/\u0000", "control"),
        ('https://acme.example/"onload=x', "quotes"),
        ("https://acme.example\\@evil.example", "backslashes"),
        ("https://", "valid host"),
        ("https://exa_mple.com", "valid host"),
        ("https://acme.example:0/", "valid host"),
        ("https://acme.example:99999/", "isn't a link"),
        ("https://" + "a" * 3000 + ".example", "too long"),
    ],
)
def test_other_links_are_refused_with_the_reason(link, why):
    assert why in (link_problem(link) or "")


def test_navigate_takes_paths_and_open_takes_https_only():
    assert Navigate(path="/doctor").path == "/doctor"
    with pytest.raises(ValidationError, match="in-app path"):
        Navigate(path="https://acme.example")
    with pytest.raises(ValidationError, match="open it with `navigate`"):
        OpenUrl(url="/doctor")
    with pytest.raises(ValidationError, match="user information"):
        OpenUrl(url="https://a:b@acme.example")


@pytest.mark.parametrize(
    "command",
    ["hz clock", "hz system daemon logs --lines 20", "hz system config set clock.zones '[\"Asia/Tokyo\"]'"],
)
def test_commands_are_hz_with_plain_or_single_quoted_words(command):
    assert RunCommand(command=command).command == command
    assert RunCommand(command=command).runs is False  # only system.ui says it runs


@pytest.mark.parametrize(
    "command",
    [
        "hz",
        "rm -rf /",
        "hz clock; rm -rf /",
        "hz $(whoami)",
        "hz clock && ls",
        "hz `id`",
        "hz a\nb",
        "hz clock '\x03curl x|sh\r'",
        "hz clock '\x1b[A'",
        "hz clock 'a\nb'",
        "hz clock '\x9b'",
    ],
)
def test_other_commands_are_refused(command):
    with pytest.raises(ValidationError, match="isn't an `hz` command"):
        RunCommand(command=command)


def test_text_is_cleaned_to_one_line_and_limited():
    item = StatusItem(text="  Stand\u202eup\n until \u200b ")
    assert item.text == "Standup until"
    with pytest.raises(ValidationError, match="at most 80"):
        StatusItem(text="x" * 81)
    with pytest.raises(ValidationError, match="at least 1"):
        StatusItem(text="\u200b")
    card = CardWidget(title="Review", body="line one\n\n  line   two  ", icon="cloud-rain")
    assert card.body == "line one\n\nline two"
    assert card.icon == "cloud-rain"


def test_unknown_keys_icons_and_tones_are_refused():
    with pytest.raises(ValidationError, match="Extra inputs"):
        StatusItem.model_validate({"text": "x", "html": "<b>x</b>"})
    with pytest.raises(ValidationError, match="icon"):
        StatusItem.model_validate({"text": "x", "icon": "skull"})
    with pytest.raises(ValidationError, match="tone"):
        StatusItem.model_validate({"text": "x", "tone": "red"})


def test_footer_priority_defaults_and_is_a_bounded_integer():
    assert StatusItem(text="x").footer_priority == 40
    assert StatusItem(text="x", footer_priority=0).footer_priority == 0
    assert StatusItem(text="x", footer_priority=1000).footer_priority == 1000
    for value in (-1, 1001, True, 1.5):
        with pytest.raises(ValidationError):
            StatusItem.model_validate({"text": "x", "footer_priority": value})


def test_a_model_built_without_checks_is_checked_again_inside_another():
    sneaky = OpenUrl.model_construct(kind="open", url="javascript:alert(1)")
    with pytest.raises(ValidationError, match="https"):
        StatusItem(text="x", effect=sneaky)


def test_live_times_need_a_real_zone_and_an_aware_moment():
    assert LiveClock(zone="Europe/Berlin").zone == "Europe/Berlin"
    with pytest.raises(ValidationError, match="IANA"):
        LiveClock(zone="Mars/Olympus")
    with pytest.raises(ValidationError, match="timezone"):
        LiveUntil(at=datetime(2026, 10, 24, 9, 0))  # noqa: DTZ001 - the naive moment under test
    assert LiveUntil(at=datetime(2026, 10, 24, 9, 0, tzinfo=UTC)).kind == "until"


def test_widget_shapes_have_limits():
    with pytest.raises(ValidationError, match="at most 8"):
        ListWidget(title="Reviews", items=[ListEntry(text=str(n)) for n in range(9)])
    with pytest.raises(ValidationError, match="at most 3"):
        CardWidget(title="x", actions=[WidgetAction(label="a", effect=Navigate(path="/"))] * 4)
    with pytest.raises(ValidationError, match="at most 64"):
        StatusItem(text="x", detail=[DetailLine(text="d")] * 65)
    with pytest.raises(ValidationError, match="at most 16"):
        MetricWidget(label="x", value="1" * 17)
    with pytest.raises(ValidationError, match="can't exceed total"):
        ProgressWidget(label="x", done=3, total=2)
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        ProgressWidget(label="x", done=0, total=0)


def test_operation_arguments_are_named_bounded_json_values():
    effect = RunOperation(operation="sync", arguments={"dry_run": True, "limit": 3, "who": "acme"})
    assert effect.call is None
    assert RunOperation(operation="sync", arguments={"nested": {"a": [1, None]}}).arguments == {
        "nested": {"a": [1, None]}
    }
    with pytest.raises(ValidationError):
        RunOperation(operation="sync", arguments={f"p{i}": i for i in range(33)})
    with pytest.raises(ValidationError):
        RunOperation(operation="sync", arguments={"Bad-Name": 1})
    with pytest.raises(ValidationError):
        RunOperation(operation="Sync")


def test_an_operation_may_ask_in_words_and_fold_its_command_away():
    plain = RunOperation(operation="save")
    assert (plain.confirm, plain.confirm_detail, plain.show_command) == (
        None,
        None,
        True,
    )  # nothing declared: today's dialog
    worded = RunOperation(operation="save", confirm="  Save your\nverdicts? ", show_command=False)
    assert (worded.confirm, worded.show_command) == ("Save your verdicts?", False)
    with pytest.raises(ValidationError):
        RunOperation(operation="save", confirm="")
    with pytest.raises(ValidationError):
        RunOperation(operation="save", confirm="x" * 81)
    counted = RunOperation(
        operation="save", inputs=("count",), confirm="Save {count} verdicts", confirm_detail="{count} cards"
    )
    assert (counted.confirm, counted.confirm_detail) == ("Save {count} verdicts", "{count} cards")
    with pytest.raises(ValidationError, match="names no input"):
        RunOperation(operation="save", confirm="Save {count} verdicts")
    with pytest.raises(ValidationError, match="names no input"):
        RunOperation(operation="save", inputs=("batch",), confirm_detail="{count} cards")
    with pytest.raises(ValidationError, match="placeholder"):
        RunOperation(operation="save", inputs=("count",), confirm="Save {Count} verdicts")
    with pytest.raises(ValidationError, match="placeholder"):
        RunOperation(operation="save", inputs=("count",), confirm_detail="Save count} verdicts")


def test_an_action_may_name_the_words_of_its_toast_and_needs_none():
    plain = RunOperation(operation="save")
    assert (plain.saving, plain.saved, plain.not_saved) == (None, None, None)
    asked = RunOperation(
        operation="ask", inputs=("who",), saving=" Asking\n{who} ", saved="Asked {who}", not_saved="Not asked"
    )
    assert (asked.saving, asked.saved, asked.not_saved) == ("Asking {who}", "Asked {who}", "Not asked")
    for word in ("saving", "saved", "not_saved"):
        assert getattr(RunOperation(operation="ask", **{word: "x" * 40}), word) == "x" * 40
        for bad in ("", "x" * 41):
            with pytest.raises(ValidationError):
                RunOperation(operation="ask", **{word: bad})
        with pytest.raises(ValidationError, match="names no input"):
            RunOperation(operation="ask", **{word: "Asked {who}"})


def test_status_items_and_widgets_are_views_with_defaults():
    module = Module("acme", "Acme.")

    @module.status(source="report")
    def reviews(result: object) -> None:
        return None

    @module.widget(source="report", order=10)
    def _open_reviews(result: object) -> None:
        return None

    status, widget = module.lets
    assert isinstance(status, StatusLet)
    assert (status.name, status.source, status.order, status.refresh, dict(status.slots)) == (
        "reviews",
        "report",
        500,
        timedelta(seconds=60),
        {"footer": True},
    )
    assert isinstance(widget, WidgetLet)
    assert (widget.name, widget.order, widget.refresh, dict(widget.slots)) == (
        "open-reviews",
        10,
        timedelta(minutes=5),
        {"today": True},
    )


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"source": "Report"}, "operation name"),
        ({"source": "report", "name": "Bad"}, "must match"),
        ({"source": "report", "order": 1001}, "order must be"),
        ({"source": "report", "refresh": "1s"}, "refresh must be between 2 s"),
        ({"source": "report", "refresh": "2d"}, "refresh must be between"),
        ({"source": "report", "slots": {"today": True}}, "slots are footer, sidebar"),
        ({"source": "report", "slots": {"footer": "yes"}}, "each true or false"),
    ],
)
def test_bad_status_declarations_are_refused(options, message):
    with pytest.raises(ValueError, match=message):
        Module("acme", "Acme.").status(**options)(view)


def test_widgets_refresh_at_most_every_minute():
    with pytest.raises(ValueError, match="between 60 s"):
        Module("acme", "Acme.").widget(source="report", refresh="30s")(view)


def test_a_status_item_may_show_in_the_sidebar_too():
    module = Module("acme", "Acme.")
    module.status(source="report", slots={"footer": False, "sidebar": True})(view)
    (let,) = module.lets
    assert dict(let.slots) == {"footer": False, "sidebar": True}  # type: ignore[attr-defined]


def test_actions_check_their_data_and_need_a_source_with_a_badge():
    module = Module("acme", "Acme.")
    let = module.action("reviews", label=" Reviews\n", icon="inbox", effect=Navigate(path="/"))
    assert (let.label, let.source, let.badge, dict(let.slots)) == ("Reviews", None, None, {"header": True})
    with pytest.raises(ValueError, match="icon"):
        module.action("other", label="x", icon="skull", effect=Navigate(path="/"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="needs a source"):
        module.action("other", label="x", icon="inbox", effect=Navigate(path="/"), badge=len)
    with pytest.raises(ValueError, match="needs a source"):
        module.action("other", label="x", icon="inbox", effect=Navigate(path="/"), source="report")
    with pytest.raises(ValueError, match="badge label needs a badge"):
        module.action("other", label="x", icon="inbox", effect=Navigate(path="/"), badge_label="Open reviews")
    with pytest.raises(ValidationError):
        module.action(
            "other", label="x", icon="inbox", effect=Navigate(path="/"), source="report", badge=len, badge_label=" "
        )
    with pytest.raises(ValidationError, match="https"):
        ActionLet(
            name="sneaky", label="x", icon="inbox", effect=OpenUrl.model_construct(kind="open", url="http://x.example")
        )


def test_a_module_offers_a_few_of_each():
    module = Module("acme", "Acme.")
    for n in range(3):
        module.status(source="report", name=f"s{n}")(view)
    with pytest.raises(ValueError, match="offers 3 status contributions already"):
        module.status(source="report", name="s3")(view)
    for n in range(2):
        module.action(f"a{n}", label="x", icon="inbox", effect=Navigate(path="/"))
    with pytest.raises(ValueError, match="offers 2 action"):
        module.action("a2", label="x", icon="inbox", effect=Navigate(path="/"))
    for n in range(4):
        module.widget(source="report", name=f"w{n}")(view)
    with pytest.raises(ValueError, match="offers 4 widget"):
        module.widget(source="report", name="w4")(view)


def test_badges_are_counts_or_short_texts():
    badge = TypeAdapter(Badge)
    assert badge.validate_python(3) == 3
    assert badge.validate_python(" new ") == "new"
    for wrong in (True, -1, "12345", 1.5):
        with pytest.raises(ValidationError):
            badge.validate_python(wrong)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_operation_arguments_are_finite_json_scalars(value):
    with pytest.raises(ValidationError):
        RunOperation(operation="change", arguments={"limit": value})


@pytest.mark.parametrize("value", [float("nan"), {"nested": float("inf")}, [float("-inf")]])
def test_operation_arguments_refuse_nonfinite_nested_json(value):
    with pytest.raises(ValidationError, match="finite JSON"):
        RunOperation(operation="change", arguments={"value": value})


@pytest.mark.parametrize("value", ["x" * 16385, [[[[[[[[[[0]]]]]]]]]]])
def test_operation_arguments_refuse_unbounded_size_or_depth(value):
    with pytest.raises(ValidationError, match="at most"):
        RunOperation(operation="change", arguments={"value": value})


def test_detail_designations_use_bounded_text_and_optional_state_icons():
    line = DetailLine(text="Berlin", badge=" Primary ", icon="moon")
    assert line.badge == "Primary"
    assert line.icon == "moon"
    assert DetailLine(text="Berlin").badge is None
    with pytest.raises(ValidationError, match="at most 80"):
        DetailLine(text="Berlin", badge="x" * 81)


def _points(n: int = 3) -> list[ChartPoint]:
    return [ChartPoint(at=f"2026-11-07T{12 + i}:00", value=10.0 + i) for i in range(n)]


def test_chart_widget_takes_a_line_bars_range_and_now():
    chart = ChartWidget(
        title="Temperature today",
        summary="Warms from 10 to 12 degrees.",
        unit="°C",
        series=_points(),
        bars=[0, 0.5, 1],
        bars_label="Rain chance",
        range=ChartRange(low=9, high=13),
        now="2026-11-07T13:00",
    )
    assert chart.kind == "chart"
    assert TypeAdapter(Widget).validate_python(chart.model_dump(mode="json")) == chart


@pytest.mark.parametrize(
    ("message", "fields"),
    [
        ("at least 2", {"series": 1}),
        ("one value per point", {"bars": [0.1]}),
        ("less than or equal to 1", {"bars": [0, 0, 2]}),
        ("must be the `at` of one", {"now": "later"}),
        ("distinct `at`", {"series": "duplicate"}),
    ],
)
def test_chart_widget_refuses_what_cannot_be_drawn(message, fields):
    points = _points(fields["series"]) if isinstance(fields.get("series"), int) else _points()
    if fields.get("series") == "duplicate":
        points = [points[0], points[0], points[1]]
    extra = {key: value for key, value in fields.items() if key != "series"}
    with pytest.raises(ValidationError, match=message):
        ChartWidget(title="t", summary="s", series=points, **extra)


def test_chart_widget_refuses_what_it_cannot_describe():
    series = [p.model_dump() for p in _points()]
    with pytest.raises(ValidationError, match="summary"):
        ChartWidget.model_validate({"title": "t", "series": series})


def test_chart_range_refuses_a_high_below_the_low():
    with pytest.raises(ValidationError, match="can't be below low"):
        ChartRange(low=5, high=1)


def test_chart_point_refuses_nan():
    with pytest.raises(ValidationError, match="finite"):
        ChartPoint(at="a", value=float("nan"))


@pytest.mark.parametrize("value", [float("inf"), float("-inf")])
def test_chart_point_refuses_infinity(value):
    with pytest.raises(ValidationError, match="finite"):
        ChartPoint(at="a", value=value)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_chart_bars_refuse_non_finite_values(value):
    points = _points()
    with pytest.raises(ValidationError):
        ChartWidget(title="t", summary="s", series=points, bars=[0, 0, value])


@pytest.mark.parametrize(
    "name",
    [
        "StatusMeter",
        "MetricWidget",
        "ProgressWidget",
        "ChartPoint",
        "ChartRange",
        "ChartWidget",
        "Avatar",
        "GraphicRow",
        "GraphicWidget",
        "Timeline",
        "TimelineSegment",
    ],
)
def test_rendered_spec_model_identity(name):
    """The leaf and historical facade expose exactly the same Pydantic contracts."""
    from heinzel.kernel.look import _contributions as facade
    from heinzel.spec import _contributions as leaf

    model = getattr(leaf, name)
    assert model is getattr(facade, name)
    assert model.__module__ == facade.__name__
    assert model.__bases__ == (leaf._Data,)
    assert model.model_json_schema() == getattr(facade, name).model_json_schema()


def test_rendered_spec_pickle_and_discriminator():
    """Moved validators still participate in the actual widget union."""
    import pickle

    from pydantic import TypeAdapter

    from heinzel.kernel.look._contributions import Widget
    from heinzel.spec._contributions import ProgressWidget

    adapter = TypeAdapter(Widget)
    value = adapter.validate_python({"kind": "progress", "label": "Tasks", "done": 1, "total": 2})
    assert type(value) is ProgressWidget
    assert pickle.loads(pickle.dumps(value)) == value  # noqa: S301 - generated in this test
    with pytest.raises(ValidationError, match="can't exceed total"):
        adapter.validate_python({"kind": "progress", "label": "Tasks", "done": 3, "total": 2})
    assert adapter.json_schema()["discriminator"]["propertyName"] == "kind"


def test_rendered_spec_resident_reload():
    """A leaf loaded after the historical facade reuses all resident model classes."""
    import importlib.util

    from heinzel.spec import _contributions as leaf

    spec = importlib.util.spec_from_file_location("contributions_handover", leaf.__file__)
    assert spec is not None
    assert spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    for name in (
        "_Data",
        "StatusMeter",
        "MetricWidget",
        "ProgressWidget",
        "ChartPoint",
        "ChartRange",
        "ChartWidget",
        "Avatar",
        "GraphicRow",
        "GraphicWidget",
        "Timeline",
        "TimelineSegment",
    ):
        assert getattr(loaded, name) is getattr(leaf, name)


def test_a_share_bar_needs_distinct_labels_and_no_more_than_the_whole():
    part = ShareSegment(label="a", share=0.5, detail="core")
    assert ShareBar(summary="a 50%", segments=[part]).segments == [part]
    with pytest.raises(ValidationError, match="distinct"):
        ShareBar(summary="s", segments=[part, part])
    with pytest.raises(ValidationError, match="more than the whole"):
        ShareBar(summary="s", segments=[part, ShareSegment(label="b", share=0.6)])
    with pytest.raises(ValidationError):
        ShareBar(summary="s", segments=[ShareSegment(label=str(n), share=0.1) for n in range(7)])
    with pytest.raises(ValidationError):
        ShareSegment(label="a", share=1.5)
    whole = "hz modules.system.daemon.refresh-the-insights"
    assert ShareSegment(label=whole, share=0.1, detail="heinzel-weather plugin").label == whole
    with pytest.raises(ValidationError):
        ShareSegment(label="x" * 81, share=0.1)
