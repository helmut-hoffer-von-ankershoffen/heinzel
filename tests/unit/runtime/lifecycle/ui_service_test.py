"""`system.ui` runs each contribution in isolation and builds what only the server may say (ADR 0056)."""

from typing import Annotated

import pytest
from pydantic import Field

from heinzel import (
    CardWidget,
    HeinzelError,
    ListEntry,
    ListWidget,
    MetricWidget,
    Module,
    Navigate,
    RunCommand,
    RunOperation,
    Status,
    StatusItem,
    WidgetAction,
)
from heinzel.kernel import user_config_dir
from heinzel.modules.system.ui import UiService
from heinzel.modules.system.ui import contributions as health

pytestmark = pytest.mark.unit


def acme() -> Module:  # noqa: C901 - one test module with every kind of source and contribution
    """A module with sources of every kind, good and bad, and contributions over them."""
    module = Module("acme", "Acme reviews.")

    @module.operation
    def report() -> dict[str, int]:
        """Count the open reviews."""
        return {"open": 3}

    @module.operation(read_only=False)
    def sync(dry_run: Annotated[bool, Field(description="Only show.")] = False) -> str:
        """Sync the reviews."""
        return "synced"

    @module.operation
    def secret() -> str:
        """Fail with a secret in the message."""
        msg = "token=hunter2 leaked"
        raise RuntimeError(msg)

    @module.operation
    def broken() -> str:
        """Fail the way adapters report problems."""
        msg = "Acme is down\u202e"
        raise HeinzelError(msg)

    @module.operation(heads={"cli"})
    def private() -> str:
        """Only for the terminal."""
        return "private"

    @module.operation
    def lookup(key: Annotated[str, Field(description="What to look up.")]) -> str:
        """Look something up."""
        return key

    @module.status(source="report", order=10)
    def reviews(result: dict[str, int]) -> StatusItem:
        return StatusItem(text=f"{result['open']} reviews", effect=RunOperation(operation="sync"), footer_priority=777)

    @module.status(source="secret")
    def leaky(result: str) -> StatusItem:
        return StatusItem(text=result)

    @module.status(source="broken", order=900, slots={"footer": True, "sidebar": False})
    def down(result: str) -> StatusItem:
        return StatusItem(text=result)

    @module.widget(source="report")
    def wrong_type(result: dict[str, int]) -> str:
        return "not a widget"

    @module.widget(source="sync")
    def writes(result: str) -> None:
        return None

    @module.widget(source="private", name="private-source")
    def private_source(result: str) -> None:
        return None

    @module.widget(source="lookup")
    def needs_argument(result: str) -> None:
        return None

    module.action(
        "sync-now",
        label="Sync reviews",
        icon="zap",
        effect=RunOperation(operation="sync", arguments={"dry_run": True}),
        source="report",
        badge=lambda result: result["open"],
        badge_label=" Open  reviews ",
    )
    module.action("gone", label="Gone", icon="zap", effect=RunOperation(operation="nothing"))
    return module


@pytest.fixture
def service(make_kernel) -> UiService:
    kernel = make_kernel(builtins=True, acme=acme())
    return kernel.resolve(UiService)


def test_items_are_sorted_by_order_and_each_failure_stays_its_own(service):
    entries = [e for e in service.status() if e.module == "acme"]
    assert [e.id for e in entries] == ["acme:reviews", "acme:leaky", "acme:down"]
    reviews, leaky, down = entries
    assert reviews.item is not None
    assert reviews.item.text == "3 reviews"
    assert reviews.model_dump()["item"]["footer_priority"] == 777
    assert reviews.problem is None
    assert (leaky.item, leaky.problem) == (None, "acme:leaky failed: RuntimeError")  # never the exception's text
    assert down.problem == "acme:down: Acme is down"  # a HeinzelError's message, cleaned
    assert (reviews.refresh, down.slots) == (60, {"footer": True, "sidebar": False})


def test_an_operation_effect_carries_the_call_the_server_built(service):
    (reviews,) = service.status("acme:reviews")
    assert reviews.item is not None
    effect = reviews.item.effect
    assert isinstance(effect, RunOperation)
    assert effect.call is not None
    assert effect.call.model_dump() == {
        "method": "POST",
        "path": "/acme/sync",
        "query": {},
        "body": None,
        "command": "hz acme sync",
        "summary": "Sync the reviews.",
        "read_only": False,
        "confirm": None,
        "confirm_detail": None,
        "show_command": True,
        "saving": None,
        "saved": None,
        "not_saved": None,
        # A status item's write always asks in the dialog (ADR 0186).
        "consent": None,
        "consent_operation": None,
        "consent_plugin": None,
    }


def test_actions_get_their_badge_and_call_or_a_problem(service):
    gone, sync = [e for e in service.actions() if e.module == "acme"]  # same order: by id
    assert sync.badge_label == "Open reviews"
    assert gone.badge_label is None
    assert (sync.label, sync.icon, sync.badge, sync.slots) == ("Sync reviews", "zap", 3, {"header": True})
    assert isinstance(sync.effect, RunOperation)
    assert sync.effect.call is not None
    assert sync.effect.call.command == "hz acme sync --dry-run"
    assert sync.effect.call.query == {"dry_run": True}
    assert (gone.effect, gone.problem) == (None, "module acme has no operation `nothing`")


def test_widgets_that_cant_work_say_why(service):
    problems = {e.id: e.problem for e in service.widgets() if e.module == "acme"}
    assert problems["acme:wrong-type"] is not None
    assert "returned something the app can't show" in problems["acme:wrong-type"]
    assert (
        problems["acme:writes"] == "acme:writes: its source `sync` writes; a contribution reads a read-only operation"
    )
    assert "isn't exposed on the web head" in (problems["acme:private-source"] or "")
    assert "takes a required argument" in (problems["acme:needs-argument"] or "")


def test_doctor_names_declarations_that_cant_work_without_running_them(service, make_kernel):
    checks = make_kernel(builtins=True, acme=acme()).call(health)
    degraded = {check.name: check.detail for check in checks if check.status is Status.DEGRADED}
    assert set(degraded) == {
        "contribution acme:writes",
        "contribution acme:private-source",
        "contribution acme:needs-argument",
        "contribution acme:gone",
    }


def test_doctor_is_up_when_every_contribution_can_work(make_kernel):
    checks = make_kernel(builtins=True).call(health)
    assert [check.status for check in checks] == [Status.UP]


def test_one_item_by_id_and_an_unknown_one_named(service):
    assert [e.id for e in service.status("acme:down")] == ["acme:down"]
    with pytest.raises(HeinzelError, match=r"No contribution 'acme:nope'; there are: .*acme:reviews"):
        service.status("acme:nope")


@pytest.mark.parametrize(
    ("command", "runs"),
    [
        ("hz acme report", True),
        ("hz acme sync", False),
        ("hz acme sync --dry-run true", False),
        ("hz acme private", True),  # the terminal is the CLI, which exposes it
        ("hz acme", False),
        ("hz nothing here", False),
        ("hz system daemon install", False),
        ("hz system daemon logs --lines 5", True),
    ],
)
def test_a_command_runs_as_typed_only_when_it_names_a_read_only_operation(service, command, runs):
    assert service.runs(command) is runs


def test_effects_inside_widgets_are_resolved_and_a_bad_one_fails_the_widget(service, make_kernel):
    module = Module("beta", "Beta.")

    @module.operation
    def data() -> int:
        """Return a number."""
        return 1

    @module.widget(source="data")
    def card(result: int) -> CardWidget:
        return CardWidget(
            title="Beta",
            actions=[
                WidgetAction(label="Open", effect=Navigate(path="/doctor")),
                WidgetAction(label="Data", effect=RunCommand(command="hz beta data")),
            ],
        )

    @module.widget(source="data")
    def listed(result: int) -> ListWidget:
        return ListWidget(title="Beta", items=[ListEntry(text="x", effect=RunOperation(operation="missing"))])

    @module.widget(source="data")
    def metric(result: int) -> MetricWidget:
        return MetricWidget(label="Beta", value=str(result))

    ui = make_kernel(builtins=True, beta=module).resolve(UiService)
    card_entry, listed_entry, metric_entry = [e for e in ui.widgets() if e.module == "beta"]
    assert isinstance(card_entry.widget, CardWidget)
    second = card_entry.widget.actions[1].effect
    assert isinstance(second, RunCommand)
    assert second.runs is True
    assert (listed_entry.widget, listed_entry.problem) == (None, "beta: module beta has no operation `missing`")
    assert isinstance(metric_entry.widget, MetricWidget)


def test_operation_arguments_must_fit_the_operation(make_kernel):
    module = Module("gamma", "Gamma.")

    @module.operation(read_only=False)
    def act(count: Annotated[int, Field(description="How many.", ge=1)]) -> int:
        """Act."""
        return count

    module.action("missing", label="x", icon="zap", effect=RunOperation(operation="act"))
    module.action("wrong", label="x", icon="zap", effect=RunOperation(operation="act", arguments={"count": 0}))
    ui = make_kernel(builtins=True, gamma=module).resolve(UiService)
    missing, wrong = [e for e in ui.actions() if e.module == "gamma"]
    assert missing.problem == "`act` needs count"
    assert (wrong.problem or "").startswith("`act` argument count: Input should be greater than or equal to 1")
    other = Module("delta", "Delta.")
    other.operation(act)
    other.action("extra", label="x", icon="zap", effect=RunOperation(operation="act", arguments={"count": 1, "x": 2}))
    (extra,) = [e for e in make_kernel(builtins=True, delta=other).resolve(UiService).actions() if e.module == "delta"]
    assert extra.problem == "`act` takes no argument x"


def test_a_view_form_types_only_a_private_mutation_s_declared_inputs(make_kernel):
    def forms(name: str, first: RunOperation, second: RunOperation) -> Module:
        module = Module(name, "Forms.")

        @module.operation(read_only=False, private=True)
        def send(text: Annotated[str, Field(description="What to send.")], urgent: bool = False) -> str:
            """Send something."""
            return text

        @module.operation(read_only=False)
        def public(text: Annotated[str, Field(description="Text.")]) -> str:
            """Public."""
            return text

        module.action("first", label="x", icon="zap", effect=first)
        module.action("second", label="x", icon="zap", effect=second)
        return module

    ok = RunOperation(
        operation="send",
        inputs=("text",),
        confirm="Send {text}",
        confirm_detail="One line.",
        show_command=False,
        saving="Sending",
        saved="Sent",
        not_saved="Not sent",
    )
    query = RunOperation(operation="public", inputs=("text",))
    twice = RunOperation(operation="send", arguments={"text": "a"}, inputs=("text",))
    unknown = RunOperation(operation="send", inputs=("text", "other"))
    kernel = make_kernel(builtins=True, epsilon=forms("epsilon", ok, query), zeta=forms("zeta", twice, unknown))
    entries = {e.id: e for e in kernel.resolve(UiService).actions()}
    good = entries["epsilon:first"]
    assert good.problem is None
    assert isinstance(good.effect, RunOperation)
    assert good.effect.inputs == ("text",)
    assert good.effect.call is not None
    assert (good.effect.call.method, good.effect.call.body, good.effect.call.command) == ("POST", {}, "hz epsilon send")
    # The plugin's words for the confirmation reach the call the app runs; the command stays, folded away.
    assert (good.effect.call.confirm, good.effect.call.confirm_detail, good.effect.call.show_command) == (
        "Send {text}",
        "One line.",
        False,
    )
    assert (good.effect.call.saving, good.effect.call.saved, good.effect.call.not_saved) == (
        "Sending",
        "Sent",
        "Not sent",
    )
    assert entries["epsilon:second"].problem == (
        "`public` takes what a person types only as a private mutation with a JSON body"
    )
    assert entries["zeta:first"].problem == "`send` argument text is both fixed and typed"
    assert entries["zeta:second"].problem == "`send` takes no argument other"


def test_show_and_hide_write_the_person_s_choice_per_slot(service):
    shown = {i.id: i.slots for i in service.show("acme:down", "sidebar", shown=True)}
    assert shown["acme:down"] == {"footer": True, "sidebar": True}
    hidden = {i.id: i.slots for i in service.show("acme:down", "footer", shown=False)}
    assert hidden["acme:down"] == {"footer": False, "sidebar": True}
    assert service.chosen()["acme:down"] == {"sidebar": True, "footer": False}
    (entry,) = service.status("acme:down")
    assert entry.slots == {"footer": False, "sidebar": True}
    single = {i.id: i.slots for i in service.show("acme:sync-now", None, shown=False)}  # its only slot
    assert single["acme:sync-now"] == {"header": False}
    info = next(i for i in service.listing() if i.id == "acme:sync-now")
    assert (info.kind, info.title, info.defaults) == ("action", "Sync reviews", {"header": True})


def test_restore_brings_back_every_widget_hidden_from_today_in_one_write(service, monkeypatch):
    widgets = [i.id for i in service.listing() if i.kind == "widget" and i.defaults.get("today")]
    for item in widgets[:2]:
        service.show(item, "today", shown=False)
    service.show("acme:down", "footer", shown=False)  # another slot's choice stays as it is
    writes = []
    original = service._editor.write
    monkeypatch.setattr(service._editor, "write", lambda *a: (writes.append(a), original(*a))[1])
    restored = {i.id: i.slots for i in service.restore("today")}
    assert len(writes) == 1
    assert all(restored[item]["today"] for item in widgets)
    assert restored["acme:down"]["footer"] is False
    assert service.restore("today") == service.listing()  # nothing hidden: nothing written
    assert len(writes) == 1


def test_show_refuses_an_unknown_id_or_slot(service):
    with pytest.raises(HeinzelError, match="No contribution 'acme:nope'"):
        service.show("acme:nope", None, shown=True)
    with pytest.raises(HeinzelError, match="shows in footer, sidebar; name one with --slot"):
        service.show("acme:down", None, shown=True)
    with pytest.raises(HeinzelError, match="shows in header"):
        service.show("acme:sync-now", "footer", shown=True)


def test_an_effect_that_crashes_is_its_entry_s_problem_only(service, monkeypatch):
    def crash(*args: object) -> None:
        msg = "secret detail"
        raise RuntimeError(msg)

    monkeypatch.setattr(UiService, "_call", crash)
    sync = next(e for e in service.actions() if e.id == "acme:sync-now")
    assert (sync.effect, sync.problem) == (None, "acme:sync-now failed: RuntimeError")
    reviews = next(e for e in service.status() if e.id == "acme:reviews")
    assert (reviews.item, reviews.problem) == (None, "acme failed: RuntimeError")
    assert next(e for e in service.status() if e.id == "acme:down").problem == "acme:down: Acme is down"


def test_a_toggle_writes_only_the_user_file_s_choices(service, monkeypatch):
    monkeypatch.setenv("HZ_SYSTEM_UI__CONTRIBUTIONS", '{"acme:reviews": {"footer": false}}')
    assert service.chosen()["acme:reviews"] == {"footer": False}
    service.show("acme:down", "sidebar", shown=True)
    monkeypatch.delenv("HZ_SYSTEM_UI__CONTRIBUTIONS")
    assert service.chosen() == {"acme:down": {"sidebar": True}}  # the variable's choice stayed out of the file


def test_a_broken_user_table_is_refused_not_overwritten(service):
    path = user_config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[system.ui.contributions."acme:down"]\nsidebar = "maybe"\n', encoding="utf-8")
    with pytest.raises(HeinzelError, match="isn't valid; fix or remove it first"):
        service.show("acme:down", "footer", shown=False)
    assert "maybe" in path.read_text(encoding="utf-8")


def test_a_graphic_widget_is_data_with_a_size_and_a_dressed_avatar():
    from pydantic import ValidationError

    from heinzel import Avatar, GraphicWidget, MetricWidget

    graphic = GraphicWidget(label="Commute", value="12 min", avatar=Avatar(accessories=["scarf"]), size="wide")
    assert graphic.model_dump(mode="json")["avatar"] == {"accessories": ["scarf"]}
    assert MetricWidget(label="x", value="1").size is None
    with pytest.raises(ValidationError):
        GraphicWidget(label="Commute", value="12 min", size="huge")
    with pytest.raises(ValidationError):
        Avatar(accessories=["cape"])


HELGA = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB"


def brief(**more):
    """A Heinzel's report for Today: longer than a card's body, in small Markdown."""
    from heinzel import HeinzelLook, LiveTime, TextWidget, WidgetHeinzel

    text = "## Today\n\n**Two meetings.** See [the plan](https://example.org/plan).\n\n- One\n  - Two\n\n"
    return TextWidget(
        title="Morning brief",
        text=text + "And so on. " * 40,
        made_at=LiveTime(at="2026-03-04T06:00:41Z"),
        heinzel=WidgetHeinzel(session_id=HELGA, name="Helga", look=HeinzelLook(hat="green")),
        **more,
    )


def test_a_whole_text_reaches_an_older_app_as_a_card_with_its_start(make_kernel):
    from heinzel import WidgetView, WidgetViews
    from heinzel.modules.system.ui import render_widgets

    module = Module("acme", "Reports.")

    @module.operation
    def report() -> str:
        """Say something long."""
        return "x"

    @module.operation(read_only=False)
    def publish() -> str:
        """Publish it."""
        return "done"

    yes = WidgetAction(label="Publish", effect=RunOperation(operation="publish"))

    @module.widget(source="report", order=1)
    def alone(result: str):
        return brief(actions=[yes])

    @module.widget(source="report", order=2)
    def several(result: str):
        return WidgetViews(views=[WidgetView(id="one", label="One", widget=brief())])

    @module.widget(source="report", order=3)
    def forged(result: str) -> CardWidget:
        return CardWidget(title="Short", whole=brief())

    service = make_kernel(builtins=True, acme=module).resolve(UiService)
    one, two, three = (entry for entry in service.widgets() if entry.module == "acme")
    assert one.problem is None
    card = one.widget
    assert (card.kind, card.title, one.title) == ("card", "Morning brief", "Morning brief")
    assert card.body.startswith("Today\n\nTwo meetings. See the plan.\n\n- One\n- Two\n\nAnd so on.")
    assert len(card.body) <= 280
    assert card.body.endswith("…")
    assert card.whole.text.count("And so on.") == 40
    assert "  - Two" in card.whole.text  # what Markdown reads as a list in a list
    assert card.actions[0].effect.call == card.whole.actions[0].effect.call != None  # noqa: E711 - both resolved
    assert two.views[0].widget.whole.heinzel.name == "Helga"
    assert three.widget.whole is None  # only the host says what a card stands for
    assert str(render_widgets([one, two, three]).columns[1]._cells[0]) == "text: Morning brief (Helga)"


def test_a_heinzel_on_a_card_takes_exactly_the_choices_of_its_own_look():
    from typing import get_args

    from heinzel import HeinzelLook
    from heinzel.modules.heinzel._session_models import HeinzelAppearance

    def choices(annotation):
        # Each side has a name of its own for the same list of colours: what counts is what stands in it.
        parts = [getattr(part, "__value__", part) for part in get_args(annotation) or [annotation]]
        return [part if part is type(None) else get_args(part) or part for part in parts]

    here, there = (
        {name: choices(field.annotation) for name, field in look.model_fields.items()}
        for look in (HeinzelLook, HeinzelAppearance)
    )
    assert here == there
    assert "green" in here["trousers"][0]
    chosen = HeinzelAppearance(age="old", beard="long", hat="ochre", build="round", accessories=["scarf"])
    assert HeinzelLook.model_validate(chosen.model_dump()).model_dump() == chosen.model_dump()


@pytest.mark.parametrize("wrong", [{"text": ""}, {"text": "x" * 4001}, {"image": "https://example.org/a.png"}])
def test_a_whole_text_refuses_nothing_too_much_and_pictures(wrong):
    from pydantic import ValidationError

    from heinzel import TextWidget

    with pytest.raises(ValidationError):
        TextWidget.model_validate({"title": "Brief", "text": "Good morning.", **wrong})


def test_a_graphic_widget_renders_as_text():
    from heinzel import GraphicWidget
    from heinzel.modules.system.ui import render_widgets
    from heinzel.modules.system.ui._models import WidgetEntry

    entry = WidgetEntry(
        id="acme:w",
        module="acme",
        plugin=None,
        order=1,
        refresh=60,
        slots={"today": True},
        widget=GraphicWidget(label="Commute", value="12 min", caption="Light traffic"),
    )
    assert render_widgets([entry]) is not None


def test_every_listing_reads_as_text_in_the_terminal(service):
    from rich.console import Console

    from heinzel.modules.system import ui

    service.show("acme:down", "footer", shown=False)
    restored = ui.restore(service, "footer")  # the CLI's Restore all, through the operation itself
    assert next(i for i in restored if i.id == "acme:down").slots["footer"] is True
    console = Console(width=240, record=True)
    for renderable in (
        ui.render_status(ui.status(service)),
        ui.render_actions(ui.actions(service)),
        ui.render_widgets(ui.widgets(service)),
        ui.render_listing(ui.list_(service)),
        ui.render_navigation(ui.navigation(service)),
        ui.render_status([]),
        ui.render_listing([]),
        ui.render_navigation([]),
    ):
        console.print(renderable)
    text = console.export_text()
    assert "acme:down" in text
    assert "Sync reviews" in text
    assert "footer on" in text
    assert "Nothing is contributed" in text
    assert ui.views(service) == service.views()


def _row(label: str = "Sun", **fields: object) -> dict[str, object]:
    return {"label": label, "icon": "cloud-snow", "icon_label": "Snow", "value": "-4 to 0°C", **fields}


def test_a_graphic_widget_keeps_its_old_shape_and_adds_a_detail_and_compact_rows():
    from pydantic import ValidationError

    from heinzel import GraphicRow, GraphicWidget

    old = GraphicWidget.model_validate({"kind": "graphic", "label": "Commute", "value": "12 min", "caption": "Light"})
    assert (old.rows, old.detail) == ([], None)  # a plugin built before rows still validates unchanged
    assert old.row_layout == "columns"  # data without a layout keeps the layout it was drawn with
    assert GraphicWidget(label="Timezones", value="14:20", row_layout="stacked").row_layout == "stacked"
    detail = "Partly cloudy · feels like -7°C, wear a scarf, the wind picks up after noon and the roads may be icy"
    graphic = GraphicWidget(
        label="Weather today",
        value="-3°C",
        caption="Berlin",
        detail=detail,
        rows=[GraphicRow.model_validate(_row(label=day, detail="0% rain")) for day in ("Sun", "Mon", "Tue")],
    )
    assert graphic.detail == detail
    assert graphic.model_dump(mode="json")["rows"][0] == {
        "label": "Sun",
        "value": "-4 to 0°C",
        "icon": "cloud-snow",
        "icon_label": "Snow",
        "detail": "0% rain",
        "hint": None,
        "clock_zone": None,
        "tone": "neutral",
        "timeline": None,
        "spark": None,
    }
    refused = [
        {"caption": "x" * 81},  # the caption stays one line of 80
        {"detail": "x" * 161},
        {"rows": [_row(label=f"D{n}") for n in range(6)]},  # at most five
        {"rows": [_row(), _row()]},  # each label once
        {"rows": [{"label": "Sun", "value": "1°C", "icon": "sun"}]},  # an icon needs its words
        {"rows": [{"label": "Sun", "value": "1°C", "icon_label": "Sunny"}]},  # words for no icon
        {"rows": [_row(label="A very long day name")]},
        {"rows": [_row(value="from -4 up to 0 °C today")]},
        {"rows": [_row(hint="h" * 81)]},
        {"rows": [_row(icon="snowman")]},
        {"row_layout": "sideways"},
    ]
    for fields in refused:
        with pytest.raises(ValidationError):
            GraphicWidget.model_validate({"label": "Weather", "value": "-3°C", **fields})


def test_a_row_carries_a_generic_24_hour_timeline_with_words_and_bounds():
    from pydantic import ValidationError

    from heinzel import GraphicRow, Timeline

    def strip(**fields: object) -> dict[str, object]:
        return {
            "summary": "Works 09:00 to 17:00; now 14:20, at work",
            "segments": [
                {"start_minute": 0, "end_minute": 420, "kind": "night"},
                {"start_minute": 540, "end_minute": 1020, "kind": "work"},
                {"start_minute": 1020, "end_minute": 1440, "kind": "off"},
            ],
            "now_minute": 860,
            **fields,
        }

    row = GraphicRow.model_validate({"label": "Berlin", "value": "14:20", "timeline": strip()})
    assert row.timeline is not None
    assert [s.kind for s in row.timeline.segments] == ["night", "work", "off"]
    assert Timeline.model_validate(strip(now_minute=None)).now_minute is None
    one = [{"start_minute": 0, "end_minute": 60, "kind": "work"}]
    for fields in (
        {"summary": ""},  # the words are required
        {"segments": []},
        {"segments": [{"start_minute": 600, "end_minute": 600, "kind": "work"}]},  # empty
        {"segments": [{"start_minute": 0, "end_minute": 1441, "kind": "work"}]},  # past the day
        {"segments": [{"start_minute": -1, "end_minute": 60, "kind": "work"}]},
        {"segments": [{"start_minute": 0, "end_minute": 60, "kind": "lunch"}]},
        {"segments": [*one, {"start_minute": 30, "end_minute": 90, "kind": "off"}]},  # overlapping
        {"segments": [{"start_minute": 120, "end_minute": 180, "kind": "off"}, *one]},  # out of order
        {"segments": [{"start_minute": n * 60, "end_minute": n * 60 + 30, "kind": "off"} for n in range(13)]},
        {"now_minute": 1440},
    ):
        with pytest.raises(ValidationError):
            Timeline.model_validate(strip(**fields))


def test_a_graphic_and_its_rows_name_the_zone_whose_time_the_app_shows():
    from pydantic import ValidationError

    from heinzel import GraphicRow, GraphicWidget

    row = GraphicRow(label="Berlin", value="12:00", clock_zone="Europe/Berlin")
    widget = GraphicWidget(label="Timezones", value="12:00", clock_zone="Europe/Berlin", rows=[row])
    assert (widget.clock_zone, widget.rows[0].clock_zone) == ("Europe/Berlin", "Europe/Berlin")
    assert GraphicWidget(label="Commute", value="12 min").clock_zone is None
    for shape in (GraphicWidget, GraphicRow):
        with pytest.raises(ValidationError, match="IANA time zone"):
            shape(label="Berlin", value="12:00", clock_zone="Berlin")


def test_a_widget_declares_the_names_it_replaces_and_refuses_ones_that_cannot_work():
    module = Module("weather", "Weather.")

    @module.operation
    def forecast() -> int:
        """The forecast."""
        return 1

    @module.widget(source="forecast", replaces=("forecast-today", "now"))
    def weather_today(result: int) -> None:
        return None

    @module.widget(source="forecast", replaces="older")  # one name alone
    def week(result: int) -> None:
        return None

    lets = {let.name: let for let in module.lets if hasattr(let, "replaces")}
    assert lets["weather-today"].replaces == ("forecast-today", "now")
    assert lets["week"].replaces == ("older",)
    for replaces, problem in (
        (("same",), "can't replace 'same'"),
        (("Bad Name",), "can't replace 'Bad Name'"),
        (("a", "a"), "each earlier widget once"),
        (("a", "b", "c", "d", "e"), "up to 4"),
        (("weather-today",), "is a current widget"),
        (("now",), "is replaced by 'weather-today' already"),
    ):
        with pytest.raises(ValueError, match=problem):
            module.widget(source="forecast", name="same", replaces=replaces)(lambda result: None)
    with pytest.raises(ValueError, match="is a current widget"):
        module.widget(source="forecast", name="forecast-today")(lambda result: None)


def weather() -> Module:
    """A module that merged its old `forecast-today` card into `weather-today`."""
    from heinzel import GraphicRow, GraphicWidget

    module = Module("weather", "Weather.")

    @module.operation
    def forecast() -> int:
        """The forecast."""
        return -3

    @module.widget(source="forecast", replaces=("forecast-today",))
    def weather_today(result: int) -> GraphicWidget:
        return GraphicWidget(
            label="Weather today",
            value=f"{result}°C",
            detail="Partly cloudy · feels like -7°C",
            rows=[GraphicRow(label="Sun", icon="cloud-snow", icon_label="Snow", value="-4 to 0°C", detail="0% rain")],
        )

    return module


@pytest.fixture
def merged(make_kernel) -> UiService:
    return make_kernel(builtins=True, weather=weather()).resolve(UiService)


def _user_file(text: str) -> None:
    path = user_config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_a_card_hidden_under_its_old_id_stays_hidden_under_the_new_one_once(merged):
    _user_file('[system.ui.contributions."weather:forecast-today"]\ntoday = false\n')
    listed = [i for i in merged.listing() if i.module == "weather"]
    assert [(i.id, i.slots, i.replaces) for i in listed] == [
        ("weather:weather-today", {"today": False}, ["weather:forecast-today"])
    ]
    assert merged.chosen() == {"weather:weather-today": {"today": False}}
    (entry,) = merged.widgets("weather:forecast-today")  # the old id still names the card
    assert (entry.id, entry.slots) == ("weather:weather-today", {"today": False})
    merged.show("weather:forecast-today", "today", shown=True)  # `hz system ui show OLD-ID`
    text = (user_config_dir() / "config.toml").read_text(encoding="utf-8")
    assert "forecast-today" not in text  # the write moved the choice; no second entry is left behind
    assert merged.chosen() == {"weather:weather-today": {"today": True}}


def test_a_choice_for_the_new_id_wins_and_restore_moves_the_old_one(merged):
    _user_file(
        '[system.ui.contributions."weather:forecast-today"]\ntoday = false\n'
        '[system.ui.contributions."weather:weather-today"]\ntoday = true\n'
    )
    assert merged.chosen()["weather:weather-today"] == {"today": True}
    _user_file('[system.ui.contributions."weather:forecast-today"]\ntoday = false\n')
    restored = {i.id: i.slots for i in merged.restore("today")}
    assert restored["weather:weather-today"] == {"today": True}
    assert "forecast-today" not in (user_config_dir() / "config.toml").read_text(encoding="utf-8")


def test_a_graphic_widget_with_rows_reads_as_one_line_in_the_terminal(merged):
    from rich.console import Console

    from heinzel.modules.system.ui import render_widgets

    console = Console(width=240, record=True)
    console.print(render_widgets(merged.widgets("weather:weather-today")))
    text = console.export_text()
    assert "Weather today: -3°C (Partly cloudy · feels like -7°C) | Sun: Snow -4 to 0°C (0% rain)" in text
